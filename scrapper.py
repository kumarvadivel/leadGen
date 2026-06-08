from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import InvalidSessionIdException, WebDriverException
from webdriver_manager.chrome import ChromeDriverManager
from concurrent.futures import ThreadPoolExecutor, as_completed
import undetected_chromedriver as uc
import speedtest
import threading
import time
import random
import os
import re
import sys
import argparse
import psycopg2
from docx import Document
from docx.shared import Pt, Inches, Cm
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.section import WD_ORIENT
from docx.oxml import OxmlElement

# ---------- CONFIG ----------
parser = argparse.ArgumentParser(description="Google Maps Scraper")
parser.add_argument("--head", action="store_true", help="Run browsers in headed (visible) mode instead of headless")
ARGS = parser.parse_args()

CITIES = [
    "Coimbatore",
    "Madurai",
    "Trichy",
    "Salem",
    "Tiruppur",
    "Erode",
    "Vellore",

    "Thoothukudi",
    "Tirunelveli",
    "Thanjavur",
    "Dindigul",
    "Hosur",
    "Nagercoil",
    "Karur",
    "Kanchipuram",
    "Kumbakonam",
    "Namakkal",
    "Cuddalore",
    "Nagapattinam",
    "Mayiladuthurai",
    "Ariyalur",
    "Perambalur",
    "Sivaganga",
    "Ramanathapuram",
    "Virudhunagar",
    "Rajapalayam",
    "Srivilliputhur",
    "Pollachi",
    "Udumalaipettai",
    "Gobichettipalayam",
    "Dharmapuri",
    "Krishnagiri",
    "Villupuram",
    "Tindivanam",
    "Panruti",
    "Chennai",

    "Chengalpattu",
    "Kallakurichi",
    "Kanyakumari",
    "Nilgiris",
    "Pudukkottai",
    "Ranipet",
    "Tenkasi",
    "Theni",
    "Tirupathur",
    "Tiruvallur",
    "Tiruvannamalai",
    "Tiruvarur"
]

# ---------- SCRAPE CATEGORIES ----------
# Each entry: { category, sub_category, search_query, output_dir, docx_filename, use_star_filter, scrape_sub_category }
# use_star_filter: True = hotel-style star-level filtering
# scrape_sub_category: True = extract sub_category from each place's detail page (e.g. "School", "College")
# Add new entries to scrape more categories.
SCRAPE_CATEGORIES = [
    # {
    #     "category": "hotels",
    #     "sub_category": None,          # handled per star level inside process_city_hotels
    #     "search_query": "hotels in {city}",
    #     "output_dir": "hotels-master-data_v3",
    #     "docx_filename": "all_hotels.docx",
    #     "use_star_filter": True,
    # },
    # {
    #     "category": "colleges",
    #     "sub_category": "engineering colleges",
    #     "search_query": "engineering colleges in {city}",
    #     "output_dir": "engineering-colleges-data",
    #     "docx_filename": "engineering_colleges.docx",
    #     "use_star_filter": False,
    # },
    # {
    #     "category": "colleges",
    #     "sub_category": "polytechnic colleges",
    #     "search_query": "polytechnic colleges in {city}",
    #     "output_dir": "polytechnic-colleges-data",
    #     "docx_filename": "polytechnic_colleges.docx",
    #     "use_star_filter": False,
    # },
    # {
    #     "category": "colleges",
    #     "sub_category": "arts and science colleges",
    #     "search_query": "arts and science colleges in {city}",
    #     "output_dir": "arts-and-science-colleges-data",
    #     "docx_filename": "arts_and_science_colleges.docx",
    #     "use_star_filter": False,
    # },
    {
        "category": "schools",
        "sub_category": "",
        "search_query": "schools in {city}",
        "output_dir": "schools-data",
        "docx_filename": "schools.docx",
        "use_star_filter": False,
        "scrape_sub_category": True,
    },
]

STAR_LEVELS = [5, 4, 3, 2]
PARALLEL_CITIES = 5
TABS_PER_BROWSER = 5
MIN_SPEED_MBPS = 10
NAV_RETRIES = 3
CAPTCHA_COOLDOWN = 300          # seconds to wait when CAPTCHA is detected
CAPTCHA_MAX_RETRIES = 3         # max times to retry after CAPTCHA cooldown

# Create output dirs
for _cat_cfg in SCRAPE_CATEGORIES:
    os.makedirs(_cat_cfg["output_dir"], exist_ok=True)

# ---------- DATABASE CONFIG ----------
DB_CONFIG = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "port": int(os.environ.get("DB_PORT", 5432)),
    "dbname": os.environ.get("DB_NAME", "master_data"),
    "user": os.environ.get("DB_USER", "postgres"),
    "password": os.environ.get("DB_PASSWORD", "postgres"),
}


def get_db_connection():
    """Create a new database connection (thread-safe: one per thread)."""
    return psycopg2.connect(**DB_CONFIG)


def init_db():
    """Initialize database schema and seed categories."""
    conn = get_db_connection()
    conn.autocommit = True
    cur = conn.cursor()
    sql_path = os.path.join(os.path.dirname(__file__), "db", "init.sql")
    with open(sql_path, "r") as f:
        cur.execute(f.read())
    cur.close()
    conn.close()
    print("Database initialized.")


def save_to_db(hotels, city, star_rating, sub_category=None, category="hotels"):
    """Insert scraped hotel data into PostgreSQL."""
    if not hotels:
        return
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM categories WHERE name = %s", (category,))
    row = cur.fetchone()
    if not row:
        cur.execute("INSERT INTO categories (name) VALUES (%s) RETURNING id", (category,))
        cat_id = cur.fetchone()[0]
    else:
        cat_id = row[0]

    for h in hotels:
        # Use per-place sub_category if available, otherwise fall back to the parameter
        place_sub = h.get("sub_category") or sub_category
        place_star = h.get("star_rating") if h.get("star_rating") is not None else star_rating
        cur.execute(
            """
            INSERT INTO places (category_id, name, address, phone, city, sub_category, star_rating, google_maps_url, email, website, state)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (name, city, category_id, COALESCE(sub_category, '')) DO UPDATE
            SET address = EXCLUDED.address,
                phone = EXCLUDED.phone,
                star_rating = EXCLUDED.star_rating,
                google_maps_url = EXCLUDED.google_maps_url,
                email = EXCLUDED.email,
                website = EXCLUDED.website,
                state = EXCLUDED.state,
                scraped_at = NOW()
            """,
            (cat_id, h["name"], h.get("address", ""), h.get("phone", ""),
             city, place_sub, place_star, h.get("url", ""),
             h.get("email", ""), h.get("website", ""), h.get("state", "")),
        )
    conn.commit()
    cur.close()
    conn.close()

# ---------- PAUSE / RESUME / KILL ----------
_pause_event = threading.Event()
_pause_event.set()  # starts in "running" state
_kill_event = threading.Event()  # set when user requests kill
_scraper_running = True  # flag to stop the keyboard listener when scraper finishes


class ScraperKilled(Exception):
    """Raised inside worker threads when kill is requested."""
    pass


def check_pause():
    """Block the calling thread while paused; raise ScraperKilled if killed."""
    if _kill_event.is_set():
        raise ScraperKilled("Scraper killed by user.")
    if not _pause_event.is_set():
        safe_print("  [PAUSED] Execution paused. Press 'r' to resume or 'k' to kill...")
        while not _pause_event.is_set():
            if _kill_event.is_set():
                raise ScraperKilled("Scraper killed by user.")
            _pause_event.wait(timeout=0.5)


def _keyboard_listener():
    """Background thread: reads commands from stdin.
    Type 'p' + Enter to pause, 'r' + Enter to resume, 'k' + Enter to kill,
    's' + Enter to show status."""
    while _scraper_running:
        try:
            line = sys.stdin.readline()
            if not line:
                time.sleep(0.5)
                continue
            cmd = line.strip().lower()
            if cmd == "p" and _pause_event.is_set():
                _pause_event.clear()
                safe_print("\n  *** PAUSING – all workers will pause at the next checkpoint. Type 'r' + Enter to resume. ***\n")
            elif cmd == "r" and not _pause_event.is_set():
                _pause_event.set()
                safe_print("\n  *** RESUMING – all workers continuing. Type 'p' + Enter to pause. ***\n")
            elif cmd == "k":
                _kill_event.set()
                _pause_event.set()  # unblock any paused threads so they can exit
                safe_print("\n  *** KILLING – all workers will stop at the next checkpoint. ***\n")
            elif cmd == "s":
                if _kill_event.is_set():
                    safe_print("  [STATUS] Killing...")
                elif not _pause_event.is_set():
                    safe_print("  [STATUS] Paused. Type 'r' + Enter to resume.")
                else:
                    safe_print("  [STATUS] Running.")
        except Exception:
            time.sleep(0.5)


# Thread-safe print
print_lock = threading.Lock()


def safe_print(msg):
    with print_lock:
        print(msg)


def human_delay(min_s=1.0, max_s=3.0):
    """Sleep for a random duration to mimic human behavior."""
    time.sleep(random.uniform(min_s, max_s))


def check_internet_speed(min_mbps=MIN_SPEED_MBPS):
    """Check internet connectivity and download speed.
    Returns True if download speed >= min_mbps, False otherwise."""
    safe_print("\n  Checking internet connection and speed...")
    try:
        st = speedtest.Speedtest()
        st.get_best_server()
        download_speed = st.download() / 1_000_000  # convert to Mbps
        upload_speed = st.upload() / 1_000_000
        safe_print(f"  Download: {download_speed:.1f} Mbps | Upload: {upload_speed:.1f} Mbps")
        if download_speed < min_mbps:
            safe_print(f"  Internet speed ({download_speed:.1f} Mbps) is below minimum required ({min_mbps} Mbps).")
            safe_print("  Aborting scraper. Please ensure a stable connection with at least "
                       f"{min_mbps} Mbps download speed.")
            return False
        safe_print(f"  Internet speed OK ({download_speed:.1f} Mbps >= {min_mbps} Mbps). Proceeding.\n")
        return True
    except Exception as e:
        safe_print(f"  Failed to check internet speed: {e}")
        safe_print("  No active internet connection detected. Aborting scraper.")
        return False


def navigate_with_retry(drv, url, city, retries=NAV_RETRIES):
    """Navigate to a URL with retry logic for network failures."""
    for attempt in range(1, retries + 1):
        try:
            drv.get(url)
            return True
        except (WebDriverException, InvalidSessionIdException):
            raise  # session-level errors should bubble up for driver recreation
        except Exception as e:
            if attempt < retries:
                wait_time = 5 * attempt
                safe_print(f"    [{city}] Navigation failed (attempt {attempt}/{retries}): {e}")
                safe_print(f"    [{city}] Retrying in {wait_time}s...")
                time.sleep(wait_time)
            else:
                safe_print(f"    [{city}] Navigation failed after {retries} attempts: {e}")
                raise


def detect_captcha(drv):
    """Check if the current page is showing a CAPTCHA or consent challenge."""
    try:
        page_source = drv.page_source.lower()
        captcha_indicators = [
            "recaptcha",
            "g-recaptcha",
            "captcha-form",
            "captcha_challenge",
            "unusual traffic",
            "automated queries",
            "not a robot",
            "verify you are human",
            "sorry/index",
        ]
        for indicator in captcha_indicators:
            if indicator in page_source:
                return True

        # Check for reCAPTCHA iframe
        iframes = drv.find_elements(By.TAG_NAME, "iframe")
        for iframe in iframes:
            src = (iframe.get_attribute("src") or "").lower()
            if "recaptcha" in src or "captcha" in src:
                return True

        # Check page title for blocked indicators
        title = drv.title.lower()
        if any(w in title for w in ["unusual traffic", "captcha", "blocked", "sorry"]):
            return True
    except Exception:
        pass
    return False


def wait_for_captcha_resolution(drv, city, cooldown=CAPTCHA_COOLDOWN, max_retries=CAPTCHA_MAX_RETRIES):
    """If a CAPTCHA is detected, quit the driver, wait for a cooldown period,
    then retry with a fresh headless browser and new profile.
    Returns (resolved: bool, new_driver_or_None)."""
    if not detect_captcha(drv):
        return True, None

    captcha_url = drv.current_url

    for attempt in range(1, max_retries + 1):
        safe_print(f"\n  *** [{city}] CAPTCHA detected (attempt {attempt}/{max_retries})! ***")
        safe_print(f"  *** [{city}] Cooling down for {cooldown}s before retrying... ***")

        # Quit the current driver
        try:
            drv.quit()
        except Exception:
            pass

        time.sleep(cooldown)

        # Create a fresh headless driver with a new profile
        drv = create_driver()
        try:
            drv.get(captcha_url)
            human_delay(3, 5)

            if not detect_captcha(drv):
                safe_print(f"  *** [{city}] CAPTCHA cleared after cooldown! Resuming scraping. ***")
                return True, drv
        except Exception as e:
            safe_print(f"  *** [{city}] Error during CAPTCHA retry: {e} ***")

    safe_print(f"  *** [{city}] CAPTCHA not cleared after {max_retries} cooldown retries. Continuing with fresh driver. ***")
    return False, drv


def _handle_captcha(drv, wait_obj, city):
    """Handle CAPTCHA with cooldown+retry, returning (drv, wait_obj)."""
    resolved, new_drv = wait_for_captcha_resolution(drv, city)
    if new_drv is not None:
        drv = new_drv
        wait_obj = WebDriverWait(drv, 30)
    return drv, wait_obj


_driver_counter = 0
_driver_counter_lock = threading.Lock()
_driver_create_lock = threading.Lock()
_chrome_major_version = None


def _detect_chrome_version():
    """Detect the installed Chrome major version number."""
    global _chrome_major_version
    if _chrome_major_version is not None:
        return _chrome_major_version
    import platform
    import subprocess
    try:
        if platform.system() == "Windows":
            # Try registry first, then common install paths
            for path in [
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
            ]:
                if os.path.exists(path):
                    result = subprocess.run(
                        ["powershell", "-Command", f"(Get-Item '{path}').VersionInfo.FileVersion"],
                        capture_output=True, text=True, timeout=10
                    )
                    if result.returncode == 0 and result.stdout.strip():
                        _chrome_major_version = int(result.stdout.strip().split(".")[0])
                        return _chrome_major_version
        else:
            for cmd in ["google-chrome", "google-chrome-stable", "chromium-browser", "chromium"]:
                try:
                    result = subprocess.run(
                        [cmd, "--version"], capture_output=True, text=True, timeout=10
                    )
                    if result.returncode == 0:
                        version_str = re.search(r"(\d+)\.", result.stdout)
                        if version_str:
                            _chrome_major_version = int(version_str.group(1))
                            return _chrome_major_version
                except FileNotFoundError:
                    continue
    except Exception:
        pass
    return None


def create_driver():
    """Create a headless stealth Chrome WebDriver using undetected-chromedriver.
    Each instance gets its own user-data-dir to avoid collisions in parallel mode."""
    global _driver_counter
    with _driver_counter_lock:
        _driver_counter += 1
        idx = _driver_counter

    user_data_dir = os.path.join(os.path.abspath("."), f".chrome_profile_{idx}")
    os.makedirs(user_data_dir, exist_ok=True)

    return _build_driver(user_data_dir)


def _build_driver(user_data_dir):
    """Build a headless Chrome driver with the given profile dir."""
    import platform

    # Serialize driver creation to avoid race conditions
    with _driver_create_lock:
        # Remove stale cached chromedriver to avoid conflicts (cross-platform)
        if platform.system() == "Windows":
            uc_cache = os.path.join(
                os.path.expanduser("~"), "appdata", "roaming", "undetected_chromedriver"
            )
            stale_files = [
                os.path.join(uc_cache, "undetected_chromedriver.exe"),
                os.path.join(uc_cache, "undetected", "chromedriver-win32", "chromedriver.exe"),
            ]
        else:
            uc_cache = os.path.join(os.path.expanduser("~"), ".local", "share", "undetected_chromedriver")
            stale_files = [
                os.path.join(uc_cache, "undetected_chromedriver"),
                os.path.join(uc_cache, "chromedriver"),
            ]
        for stale in stale_files:
            try:
                if os.path.exists(stale):
                    os.remove(stale)
            except OSError:
                pass

        opts = uc.ChromeOptions()
        if not ARGS.head:
            opts.add_argument("--headless=new")
        opts.add_argument("--disable-gpu")
        opts.add_argument("--window-size=1920,1080")
        opts.add_argument("--disable-popup-blocking")
        opts.add_argument("--no-first-run")
        opts.add_argument("--no-default-browser-check")
        opts.add_argument("--disable-extensions")
        opts.add_argument("--no-sandbox")
        opts.add_argument("--disable-dev-shm-usage")
        opts.add_argument(f"--user-data-dir={user_data_dir}")

        chrome_ver = _detect_chrome_version()
        drv = uc.Chrome(options=opts, version_main=chrome_ver)
    return drv


def apply_star_filter(drv, star_labels, city):
    """Click the hotel class filter and check only the specified star checkboxes."""
    try:
        hc_buttons = drv.find_elements(
            By.XPATH, '//button[.//span[text()="Hotel class"]]'
        )
        if not hc_buttons:
            safe_print(f"    [{city}] Hotel class button not found, skipping filter")
            return False

        drv.execute_script("arguments[0].click();", hc_buttons[0])
        human_delay(1.5, 3.0)

        for star in star_labels:
            labels = drv.find_elements(By.XPATH, f'//label[text()="{star}"]')
            if labels:
                drv.execute_script("arguments[0].click();", labels[0])
                human_delay(0.8, 1.5)
                safe_print(f"    [{city}] Checked {star}")
            else:
                inputs = drv.find_elements(
                    By.XPATH,
                    f'//div[@role="menuitemcheckbox"][.//label[text()="{star}"]]//input[@role="checkbox"]',
                )
                if inputs:
                    drv.execute_script("arguments[0].click();", inputs[0])
                    human_delay(0.8, 1.5)
                    safe_print(f"    [{city}] Checked {star} (via input)")

        drv.find_element(By.TAG_NAME, "body").send_keys(Keys.ESCAPE)
        human_delay(1.5, 3.0)
        safe_print(f"    [{city}] Filter applied: {', '.join(star_labels)}")
        return True
    except Exception as e:
        safe_print(f"    [{city}] Could not apply filters: {e}")
        return False


def scroll_and_collect_urls(drv):
    """Scroll the results feed and collect unique place URLs."""
    try:
        results_panel = drv.find_element(By.XPATH, '//div[@role="feed"]')
        last_height = 0
        for _ in range(15):
            drv.execute_script(
                "arguments[0].scrollTop = arguments[0].scrollHeight", results_panel
            )
            human_delay(1.5, 3.5)
            new_height = drv.execute_script(
                "return arguments[0].scrollHeight", results_panel
            )
            if new_height == last_height:
                break
            last_height = new_height
    except Exception:
        pass

    links = drv.find_elements(By.XPATH, '//a[contains(@href, "/maps/place/")]')
    unique_urls = []
    seen = set()
    for link in links:
        href = link.get_attribute("href")
        if href and "/maps/place/" in href and href not in seen:
            seen.add(href)
            unique_urls.append(href)
    return unique_urls


def _extract_aria_value(element, prefix):
    """Extract value from aria-label, stripping a known prefix like 'Address: ' or 'Phone: '."""
    val = element.get_attribute("aria-label") or ""
    if val.lower().startswith(prefix.lower()):
        val = val[len(prefix):].strip()
    return val.strip()


def _extract_from_tab(drv, city):
    """Extract hotel details from the currently active tab."""
    try:
        wait_obj = WebDriverWait(drv, 15)
        name_el = wait_obj.until(EC.presence_of_element_located((By.XPATH, '//h1')))
        name = name_el.text.strip()

        try:
            wait_obj.until(EC.presence_of_element_located(
                (By.XPATH, '//div[@role="main"]//button[@data-item-id]')
            ))
            time.sleep(1)
        except Exception:
            time.sleep(2)

        info_buttons = drv.find_elements(By.XPATH, '//div[@role="main"]//button[@data-item-id]')

        address = ""
        for btn in info_buttons:
            did = btn.get_attribute("data-item-id") or ""
            if "address" in did.lower():
                address = _extract_aria_value(btn, "Address:")
                if not address:
                    inner = btn.find_elements(By.XPATH, './/div[contains(@class,"fontBodyMedium")]')
                    if inner:
                        address = inner[0].text.strip()
                if not address:
                    address = btn.text.strip()
                if address:
                    break

        phone = ""
        for btn in info_buttons:
            did = btn.get_attribute("data-item-id") or ""
            if "phone" in did.lower():
                phone = _extract_aria_value(btn, "Phone:")
                if not phone:
                    inner = btn.find_elements(By.XPATH, './/div[contains(@class,"fontBodyMedium")]')
                    if inner:
                        phone = inner[0].text.strip()
                if not phone:
                    phone = btn.text.strip()
                if phone:
                    break

        if not phone:
            phone_link = drv.find_elements(By.XPATH, '//a[starts-with(@href,"tel:")]')
            if phone_link:
                phone = phone_link[0].get_attribute("href").replace("tel:", "").strip()

        # --- Website from detail page ---
        website = ""
        for btn in info_buttons:
            did = btn.get_attribute("data-item-id") or ""
            if "authority" in did.lower() or "website" in did.lower():
                website = _extract_aria_value(btn, "Website:")
                if not website:
                    # Try to get the href from a nested anchor
                    anchors = btn.find_elements(By.XPATH, './/a[@href]')
                    if anchors:
                        website = anchors[0].get_attribute("href") or ""
                if not website:
                    inner = btn.find_elements(By.XPATH, './/div[contains(@class,"fontBodyMedium")]')
                    if inner:
                        website = inner[0].text.strip()
                if not website:
                    website = btn.text.strip()
                if website:
                    break
        # Fallback: look for authority link
        if not website:
            try:
                auth_links = drv.find_elements(By.XPATH, '//a[@data-item-id="authority"]')
                if auth_links:
                    website = auth_links[0].get_attribute("href") or ""
            except Exception:
                pass

        # --- Email extraction ---
        email = ""
        try:
            # Check for mailto links
            mailto_links = drv.find_elements(By.XPATH, '//a[starts-with(@href,"mailto:")]')
            if mailto_links:
                email = mailto_links[0].get_attribute("href").replace("mailto:", "").strip()
            # Fallback: search page text for email patterns
            if not email:
                page_text = drv.find_element(By.TAG_NAME, "body").text
                email_match = re.search(r'[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}', page_text)
                if email_match:
                    email = email_match.group(0)
        except Exception:
            pass

        # --- State extraction from address ---
        state = ""
        try:
            if address:
                # Indian states - extract from address string
                indian_states = [
                    "Tamil Nadu", "Kerala", "Karnataka", "Andhra Pradesh", "Telangana",
                    "Maharashtra", "Gujarat", "Rajasthan", "Madhya Pradesh", "Uttar Pradesh",
                    "Bihar", "West Bengal", "Odisha", "Punjab", "Haryana",
                    "Himachal Pradesh", "Uttarakhand", "Jharkhand", "Chhattisgarh", "Goa",
                    "Assam", "Meghalaya", "Manipur", "Mizoram", "Nagaland",
                    "Tripura", "Arunachal Pradesh", "Sikkim", "Jammu and Kashmir",
                    "Puducherry", "Delhi", "Chandigarh", "Ladakh",
                    "Andaman and Nicobar Islands", "Lakshadweep", "Dadra and Nagar Haveli",
                ]
                for st in indian_states:
                    if st.lower() in address.lower():
                        state = st
                        break
        except Exception:
            pass

        # --- Sub-category / place type from detail page ---
        sub_category = ""
        try:
            cat_btn = drv.find_elements(By.XPATH,
                '//div[@role="main"]//button[contains(@jsaction,"category")]')
            if cat_btn:
                sub_category = cat_btn[0].text.strip()
        except Exception:
            pass

        # --- Star rating from detail page ---
        star_rating = None
        # Look for text like "5-star hotel", "4-star hotel" etc. in the page
        try:
            star_spans = drv.find_elements(By.XPATH,
                '//div[@role="main"]//span[contains(text(),"-star")] | '
                '//div[@role="main"]//span[contains(text(),"star hotel")] | '
                '//div[@role="main"]//*[contains(@aria-label,"star")]')
            for sp in star_spans:
                txt = (sp.text or sp.get_attribute("aria-label") or "").lower()
                m = re.search(r'(\d)\s*[-‑]?\s*star', txt)
                if m:
                    star_rating = int(m.group(1))
                    break
        except Exception:
            pass
        # Fallback: check the hotel type subtitle area
        if star_rating is None:
            try:
                subtitle_els = drv.find_elements(By.XPATH,
                    '//div[@role="main"]//button[contains(@jsaction,"category")]'
                    ' | //div[@role="main"]//span[contains(@class,"fontBodyMedium")]')
                for el in subtitle_els:
                    txt = (el.text or el.get_attribute("aria-label") or "").lower()
                    m = re.search(r'(\d)\s*[-‑]?\s*star', txt)
                    if m:
                        star_rating = int(m.group(1))
                        break
            except Exception:
                pass

        # Fallback: if name is empty, extract from the URL path
        if not name:
            try:
                current_url = drv.current_url
                url_match = re.search(r"/maps/place/([^/]+?)(?:/data=|/@|\?|$)", current_url)
                if url_match:
                    from urllib.parse import unquote as _unquote
                    name = _unquote(url_match.group(1).replace("+", " ")).strip()
            except Exception:
                pass

        return {"name": name, "address": address, "phone": phone, "star_rating": star_rating,
                "email": email, "website": website, "state": state,
                "sub_category": sub_category}
    except Exception as e:
        safe_print(f"    [{city}] Tab extract error: {e}")
        return None


def _is_tab_ready(drv):
    """Check if the current tab has loaded enough to scrape (h1 present)."""
    try:
        drv.find_element(By.XPATH, '//h1')
        return True
    except Exception:
        return False


def scrape_hotel_details(drv, wait_obj, urls, city):
    """Scrape hotels using a sliding window of tabs.
    Opens TABS_PER_BROWSER tabs concurrently. As soon as one is ready,
    scrape it, close it, and open the next URL in a new tab.
    Returns (results, drv, wait_obj) — driver may change after CAPTCHA."""
    results = []
    total = len(urls)
    if total == 0:
        return results, drv, wait_obj

    url_index = 0  # next URL to open
    # Dict: window_handle -> (url, url_index_in_list)
    active_tabs = {}
    check_pause()  # pause checkpoint before opening tabs
    main_handle = drv.current_window_handle

    # --- Open initial batch of tabs ---
    initial_count = min(TABS_PER_BROWSER, total)
    for i in range(initial_count):
        url = urls[url_index]
        if i == 0:
            navigate_with_retry(drv, url, city)
            active_tabs[main_handle] = (url, url_index)
        else:
            drv.execute_script("window.open(arguments[0], '_blank');", url)
            new_handle = drv.window_handles[-1]
            active_tabs[new_handle] = (url, url_index)
        url_index += 1

    scraped_count = 0

    # --- Sliding window: poll tabs, scrape ready ones, replace with new URLs ---
    while active_tabs:
        scraped_any = False
        handles_to_remove = []

        for handle, (url, idx) in list(active_tabs.items()):
            try:
                drv.switch_to.window(handle)
            except Exception:
                handles_to_remove.append(handle)
                continue

            if _is_tab_ready(drv):
                # Check for CAPTCHA before scraping
                old_drv_id = id(drv)
                drv, wait_obj = _handle_captcha(drv, wait_obj, city)
                if id(drv) != old_drv_id:
                    # Driver was swapped — all old tabs are gone.
                    # Collect unsscraped URLs and resume with new driver.
                    remaining = [url]
                    for h, (u, _) in active_tabs.items():
                        if h != handle:
                            remaining.append(u)
                    remaining.extend(urls[url_index:])
                    more, drv, wait_obj = scrape_hotel_details(drv, wait_obj, remaining, city)
                    results.extend(more)
                    return results, drv, wait_obj
                # Tab is ready — scrape it
                data = _extract_from_tab(drv, city)
                # Retry on transient failures (e.g. "target frame detached")
                if data is None:
                    for retry in range(2):
                        safe_print(f"    [{city}] [{scraped_count + 1}/{total}] Retry {retry + 1}/2 for {url[:60]}...")
                        try:
                            drv.get(url)
                            time.sleep(2)
                            if _is_tab_ready(drv):
                                data = _extract_from_tab(drv, city)
                                if data is not None:
                                    break
                        except Exception:
                            pass
                scraped_count += 1
                check_pause()  # pause checkpoint after each place
                if data:
                    data["url"] = url
                    results.append(data)
                    safe_print(f"    [{city}] [{scraped_count}/{total}] {data['name']} | {data['address'][:50]} | {data['phone']}")
                else:
                    safe_print(f"    [{city}] [{scraped_count}/{total}] Failed to extract")

                handles_to_remove.append(handle)
                scraped_any = True

                # Open next URL in a new tab if available
                if url_index < total:
                    next_url = urls[url_index]
                    drv.execute_script("window.open(arguments[0], '_blank');", next_url)
                    new_handle = drv.window_handles[-1]
                    active_tabs[new_handle] = (next_url, url_index)
                    url_index += 1

                # Close the scraped tab (unless it's the main handle and we still have work)
                if handle != main_handle:
                    try:
                        drv.switch_to.window(handle)
                        drv.close()
                    except Exception:
                        pass
                elif url_index >= total and len(active_tabs) - len(handles_to_remove) == 0:
                    pass  # keep main handle alive for later use
                else:
                    # Replace main tab content with next URL or blank
                    if url_index < total:
                        next_url = urls[url_index]
                        navigate_with_retry(drv, next_url, city)
                        active_tabs[main_handle] = (next_url, url_index)
                        url_index += 1
                        handles_to_remove.remove(handle)  # keep main handle active with new URL

        for h in handles_to_remove:
            active_tabs.pop(h, None)

        if not scraped_any and active_tabs:
            time.sleep(0.5)  # brief pause before re-checking

    # Ensure we're back on the main handle
    try:
        if main_handle in drv.window_handles:
            drv.switch_to.window(main_handle)
        else:
            drv.switch_to.window(drv.window_handles[0])
    except Exception:
        pass

    # Clean up any extra tabs
    for handle in drv.window_handles[1:]:
        try:
            drv.switch_to.window(handle)
            drv.close()
        except Exception:
            pass
    try:
        drv.switch_to.window(drv.window_handles[0])
    except Exception:
        pass

    return results, drv, wait_obj


def check_filters_available(drv, wait_obj, city):
    """Navigate to hotel search and check if the Hotel class filter button exists.
    Returns (bool, drv, wait_obj) — driver may change after CAPTCHA."""
    query = f"hotels in {city}"
    navigate_with_retry(drv, f"https://www.google.com/maps/search/{query.replace(' ', '+')}", city)
    human_delay(2, 4)

    # Check for CAPTCHA after navigation
    drv, wait_obj = _handle_captcha(drv, wait_obj, city)

    try:
        wait_obj.until(EC.presence_of_element_located((By.XPATH, '//div[@role="feed"]')))
    except Exception:
        time.sleep(10)
        if detect_captcha(drv):
            drv, wait_obj = _handle_captcha(drv, wait_obj, city)
    hc_buttons = drv.find_elements(By.XPATH, '//button[.//span[text()="Hotel class"]]')
    return len(hc_buttons) > 0, drv, wait_obj


def scrape_with_filter(drv, wait_obj, city, star_labels):
    """Navigate to hotel search for a city, apply given star filter, and scrape results.
    Returns (results, drv, wait_obj) — driver may change after CAPTCHA."""
    query = f"hotels in {city}"
    navigate_with_retry(drv, f"https://www.google.com/maps/search/{query.replace(' ', '+')}", city)
    human_delay(2, 4)

    # Check for CAPTCHA after navigation
    drv, wait_obj = _handle_captcha(drv, wait_obj, city)

    try:
        wait_obj.until(EC.presence_of_element_located((By.XPATH, '//div[@role="feed"]')))
    except Exception:
        time.sleep(10)
        # Re-check for CAPTCHA if feed didn't load
        if detect_captcha(drv):
            drv, wait_obj = _handle_captcha(drv, wait_obj, city)
            try:
                wait_obj.until(EC.presence_of_element_located((By.XPATH, '//div[@role="feed"]')))
            except Exception:
                pass

    if star_labels:
        apply_star_filter(drv, star_labels, city)
        human_delay(1.5, 3.0)

    urls = scroll_and_collect_urls(drv)
    return scrape_hotel_details(drv, wait_obj, urls, city)


def save_docx(data, filepath, title=None):
    """Save hotel data into a 3-column table DOCX.
    Rows auto-fit content, as many as fit per page."""
    doc = Document()

    # Set narrow margins to maximize usable space
    for section in doc.sections:
        section.top_margin = Cm(1)
        section.bottom_margin = Cm(1)
        section.left_margin = Cm(1.5)
        section.right_margin = Cm(1.5)

    style = doc.styles["Normal"]
    style.font.size = Pt(12)
    style.paragraph_format.space_before = Pt(0)
    style.paragraph_format.space_after = Pt(0)

    if title:
        heading = doc.add_heading(title, level=1)
        heading.runs[0].font.size = Pt(16)

    if not data:
        doc.add_paragraph("No hotels found.")
        doc.save(filepath)
        return filepath

    COLS = 3
    NAME_SIZE = Pt(14)
    DETAIL_SIZE = Pt(12)
    total_rows = (len(data) + COLS - 1) // COLS

    table = doc.add_table(rows=total_rows, cols=COLS)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"

    # Set uniform column widths to fill the page
    page_width = doc.sections[0].page_width - doc.sections[0].left_margin - doc.sections[0].right_margin
    col_width = page_width // COLS
    for row in table.rows:
        # Prevent row from splitting across pages
        tr = row._tr
        trPr = tr.get_or_add_trPr()
        cantSplit = OxmlElement("w:cantSplit")
        trPr.append(cantSplit)
        for cell in row.cells:
            cell.width = col_width

    index = 0
    for r in range(total_rows):
        for c in range(COLS):
            if index >= len(data):
                break
            h = data[index]
            cell = table.rows[r].cells[c]
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(4)

            run_name = p.add_run(h["name"])
            run_name.bold = True
            run_name.font.size = NAME_SIZE

            if h["address"]:
                addr_run = p.add_run(f"\n\n{h['address']}")
                addr_run.font.size = DETAIL_SIZE
            if h["phone"]:
                phone_run = p.add_run(f"\n\n📞 {h['phone']}")
                phone_run.font.size = DETAIL_SIZE
            index += 1

    doc.save(filepath)
    return filepath


def scrape_no_filter(drv, wait_obj, city, search_query):
    """Navigate to a Google Maps search query, scroll results, and scrape all place details.
    Returns (results, drv, wait_obj) — driver may change after CAPTCHA."""
    navigate_with_retry(drv, f"https://www.google.com/maps/search/{search_query.replace(' ', '+')}", city)
    human_delay(2, 4)

    drv, wait_obj = _handle_captcha(drv, wait_obj, city)

    try:
        wait_obj.until(EC.presence_of_element_located((By.XPATH, '//div[@role="feed"]')))
    except Exception:
        time.sleep(10)
        if detect_captcha(drv):
            drv, wait_obj = _handle_captcha(drv, wait_obj, city)
            try:
                wait_obj.until(EC.presence_of_element_located((By.XPATH, '//div[@role="feed"]')))
            except Exception:
                pass

    urls = scroll_and_collect_urls(drv)
    return scrape_hotel_details(drv, wait_obj, urls, city)


def process_city_category(city, city_index, total_cities, cat_cfg, max_retries=3):
    """Process a single city for a generic (non-hotel) category.
    Each city gets its own browser instance. Retries on session crashes."""
    label = cat_cfg["sub_category"] or cat_cfg["category"]
    scrape_sub = cat_cfg.get("scrape_sub_category", False)
    safe_print(f"\n{'='*60}")
    safe_print(f"  [{city_index}/{total_cities}] Processing {label}: {city}")
    safe_print(f"{'='*60}")

    for attempt in range(1, max_retries + 1):
        check_pause()  # pause checkpoint before starting city
        drv = None
        try:
            drv = create_driver()
            wait_obj = WebDriverWait(drv, 30)

            city_dir = os.path.join(cat_cfg["output_dir"], city)
            os.makedirs(city_dir, exist_ok=True)

            search_query = cat_cfg["search_query"].format(city=city)
            safe_print(f"\n  [{city}] Scraping {label} ---")
            results, drv, wait_obj = scrape_no_filter(drv, wait_obj, city, search_query)
            safe_print(f"  [{city}] Found {len(results)} {label}")

            # Save DOCX (all results combined)
            filepath = os.path.join(city_dir, cat_cfg["docx_filename"])
            title = f"{label.title()} in {city}"
            save_docx(results, filepath, title=title)
            safe_print(f"  [{city}] Saved {len(results)} {label} -> {filepath}")

            if scrape_sub:
                # Group by scraped sub_category from detail page
                by_sub = {}
                for h in results:
                    sc = h.get("sub_category", "") or ""
                    by_sub.setdefault(sc, []).append(h)

                for sc, items in by_sub.items():
                    save_to_db(items, city, None,
                               sub_category=sc,
                               category=cat_cfg["category"])
                    safe_print(f"  [{city}] Saved {len(items)} -> sub_category='{sc}'")

                # Save per-subcategory DOCX files
                for sc, items in by_sub.items():
                    if sc:
                        sc_filename = sc.lower().replace(" ", "_") + ".docx"
                        sc_path = os.path.join(city_dir, sc_filename)
                        save_docx(items, sc_path, title=f"{sc} in {city}")
            else:
                # Use the config-level sub_category for all results
                save_to_db(results, city, None,
                           sub_category=cat_cfg["sub_category"],
                           category=cat_cfg["category"])
            safe_print(f"  [{city}] Saved {len(results)} {label} to DB")

            safe_print(f"\n  [{city}] DONE ({label})")
            return  # success
        except (InvalidSessionIdException, WebDriverException) as e:
            safe_print(f"  [{city}] Session crashed (attempt {attempt}/{max_retries}): {e}")
            if attempt < max_retries:
                safe_print(f"  [{city}] Retrying with a new browser...")
                human_delay(3, 6)
            else:
                safe_print(f"  [{city}] FAILED after {max_retries} attempts ({label}): {e}")
        except Exception as e:
            safe_print(f"  [{city}] FAILED ({label}): {e}")
            return  # non-recoverable error, don't retry
        finally:
            if drv:
                try:
                    drv.quit()
                except OSError:
                    pass


def process_city(city, city_index, total_cities, cat_cfg=None, max_retries=3):
    """Process a single city: scrape all star levels and save documents.
    Each city gets its own browser instance. Retries on session crashes."""
    safe_print(f"\n{'='*60}")
    safe_print(f"  [{city_index}/{total_cities}] Processing Hotels: {city}")
    safe_print(f"{'='*60}")

    for attempt in range(1, max_retries + 1):
        check_pause()  # pause checkpoint before starting city
        drv = None
        try:
            drv = create_driver()
            wait_obj = WebDriverWait(drv, 30)
            drv, wait_obj = _process_city_inner(drv, wait_obj, city, cat_cfg)
            return  # success
        except (InvalidSessionIdException, WebDriverException) as e:
            safe_print(f"  [{city}] Session crashed (attempt {attempt}/{max_retries}): {e}")
            if attempt < max_retries:
                safe_print(f"  [{city}] Retrying with a new browser...")
                human_delay(3, 6)
            else:
                safe_print(f"  [{city}] FAILED after {max_retries} attempts: {e}")
        except Exception as e:
            safe_print(f"  [{city}] FAILED: {e}")
            return  # non-recoverable error, don't retry
        finally:
            if drv:
                try:
                    drv.quit()
                except OSError:
                    pass


def _process_city_inner(drv, wait_obj, city, cat_cfg):
    """Inner logic for process_city, separated to allow clean retry.
    Returns (drv, wait_obj) -- driver may change after CAPTCHA."""
    city_dir = os.path.join(cat_cfg["output_dir"], city)
    os.makedirs(city_dir, exist_ok=True)

    star_data = {}

    # Check if star filters exist (quick check, no scraping)
    filter_ok, drv, wait_obj = check_filters_available(drv, wait_obj, city)

    if filter_ok:
        # --- FILTER MODE: filters work for this city ---
        for star in STAR_LEVELS:
            check_pause()  # pause checkpoint before each star level
            label = f"{star}-star"
            safe_print(f"\n  [{city}] Scraping {label} hotels ---")
            hotels, drv, wait_obj = scrape_with_filter(drv, wait_obj, city, [label])
            star_data[star] = hotels
            safe_print(f"  [{city}] Found {len(hotels)} {label} hotels")

            filepath = os.path.join(city_dir, f"{star}_star_hotels.docx")
            save_docx(hotels, filepath, title=f"{star}-Star Hotels in {city}")
            save_to_db(hotels, city, star, sub_category=f"{star}-Star")
            safe_print(f"  [{city}] Saved {len(hotels)} {label} hotels to DB")

        # All hotels (no filter) -- scrape once more for the complete list
        safe_print(f"\n  [{city}] Scraping ALL hotels ---")
        all_hotels, drv, wait_obj = scrape_with_filter(drv, wait_obj, city, [])

        # Save "Others" to DB
        starred_names = set()
        for star_hotels in star_data.values():
            for h in star_hotels:
                starred_names.add(h["name"])
        others = [h for h in all_hotels if h["name"] not in starred_names]
        if others:
            save_to_db(others, city, None, sub_category="Others")
            safe_print(f"  [{city}] Saved {len(others)} 'Others' hotels to DB")
    else:
        # --- FALLBACK MODE: no filters, scrape ALL once and categorize by detail page star rating ---
        safe_print(f"  [{city}] Filters not available -- scraping ALL hotels once, categorizing by detail page star rating")
        all_hotels, drv, wait_obj = scrape_with_filter(drv, wait_obj, city, [])

        for h in all_hotels:
            sr = h.get("star_rating")
            if sr and sr in STAR_LEVELS:
                star_data.setdefault(sr, []).append(h)
            else:
                star_data.setdefault(0, []).append(h)  # 0 = Others

        for star in STAR_LEVELS:
            hotels = star_data.get(star, [])
            safe_print(f"  [{city}] Detected {len(hotels)} {star}-star hotels from detail pages")
            filepath = os.path.join(city_dir, f"{star}_star_hotels.docx")
            save_docx(hotels, filepath, title=f"{star}-Star Hotels in {city}")
            save_to_db(hotels, city, star, sub_category=f"{star}-Star")

        others_fb = star_data.get(0, [])
        if others_fb:
            save_to_db(others_fb, city, None, sub_category="Others")
            safe_print(f"  [{city}] Saved {len(others_fb)} 'Others' (no star detected) to DB")

    # Combined 5+4+3 star document
    combined_543 = star_data.get(5, []) + star_data.get(4, []) + star_data.get(3, [])
    filepath_543 = os.path.join(city_dir, "5_4_3_star_hotels.docx")
    save_docx(combined_543, filepath_543, title=f"5, 4 & 3-Star Hotels in {city}")
    safe_print(f"\n  [{city}] Saved 5+4+3 star ({len(combined_543)} hotels) -> {filepath_543}")

    # All hotels document — reuse already scraped data
    filepath_all = os.path.join(city_dir, "all_hotels.docx")
    save_docx(all_hotels, filepath_all, title=f"All Hotels in {city}")
    safe_print(f"  [{city}] Saved all hotels ({len(all_hotels)} hotels) -> {filepath_all}")

    safe_print(f"\n  [{city}] DONE")
    return drv, wait_obj


# ---------- MAIN: CONTINUOUS PARALLEL POOL ----------
def run_scraper():
    global _scraper_running
    if not check_internet_speed():
        return
    init_db()
    total = len(CITIES)

    # Start keyboard listener for pause/resume
    _scraper_running = True
    kb_thread = threading.Thread(target=_keyboard_listener, daemon=True)
    kb_thread.start()
    safe_print("  Type 'p' + Enter to PAUSE, 'r' + Enter to RESUME, 'k' + Enter to KILL, 's' + Enter for STATUS.\n")

    for cat_cfg in SCRAPE_CATEGORIES:
        label = cat_cfg["sub_category"] or cat_cfg["category"]

        safe_print(f"\n{'#'*60}")
        safe_print(f"  Processing {total} cities ({label.upper()}) with {PARALLEL_CITIES} parallel workers")
        safe_print(f"  {TABS_PER_BROWSER} tabs per browser for faster scraping")
        safe_print(f"{'#'*60}")

        start_time = time.time()
        completed_count = 0
        count_lock = threading.Lock()

        # Pick the right processor
        if cat_cfg["use_star_filter"]:
            worker_fn = lambda city, idx, tot: process_city(city, idx, tot, cat_cfg)
        else:
            worker_fn = lambda city, idx, tot: process_city_category(city, idx, tot, cat_cfg)

        with ThreadPoolExecutor(max_workers=PARALLEL_CITIES) as executor:
            futures = {
                executor.submit(worker_fn, city, i + 1, total): city
                for i, city in enumerate(CITIES)
            }
            for future in as_completed(futures):
                city = futures[future]
                try:
                    future.result()
                except ScraperKilled:
                    safe_print(f"  [{city}] Stopped (killed by user).")
                except Exception as e:
                    safe_print(f"  [{city}] Thread error ({label}): {e}")

                with count_lock:
                    completed_count += 1
                    elapsed = time.time() - start_time
                    avg_per_city = elapsed / completed_count
                    remaining = total - completed_count
                    eta_seconds = avg_per_city * remaining
                    elapsed_m, elapsed_s = divmod(int(elapsed), 60)
                    eta_m, eta_s = divmod(int(eta_seconds), 60)
                    safe_print(f"\n  \u23f1  {completed_count}/{total} cities done ({label}) | "
                               f"Elapsed: {elapsed_m}m {elapsed_s}s | "
                               f"ETA: {eta_m}m {eta_s}s\n")

        cat_elapsed = time.time() - start_time
        m, s = divmod(int(cat_elapsed), 60)
        safe_print(f"\n{label.title()} done! All {total} cities processed in {m}m {s}s.")

    _scraper_running = False  # stop the keyboard listener


run_scraper()