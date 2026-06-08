"""
scrapper_lightpanda.py — Google Maps Scraper (Playwright / Lightpanda Edition)

A rewrite of scrapper.py using Playwright instead of Selenium.
Can connect to a Lightpanda headless browser via CDP, or use Playwright's
built-in Chromium.

Usage:
  # Default: Playwright Chromium (headless)
  python scrapper_lightpanda.py

  # Headed mode (visible browser — Chromium only)
  python scrapper_lightpanda.py --head

  # Connect to Lightpanda via CDP
  #   First start Lightpanda:  lightpanda --host 127.0.0.1 --port 9222
  python scrapper_lightpanda.py --lightpanda ws://127.0.0.1:9222

Requirements:
  pip install playwright psycopg2-binary python-docx speedtest-cli
  playwright install chromium
  # Optional (stealth for native Chromium mode):
  pip install playwright-stealth

NOTE: Lightpanda has limited JavaScript support. Google Maps is a heavy
JS application — Lightpanda may not render it fully. Native Chromium mode
is recommended for production use. Lightpanda mode is experimental.
"""

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
from concurrent.futures import ThreadPoolExecutor, as_completed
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
from docx.shared import Pt, Cm
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement

try:
    from playwright_stealth import stealth_sync
    HAS_STEALTH = True
except ImportError:
    HAS_STEALTH = False

# ---------- CONFIG ----------
parser = argparse.ArgumentParser(description="Google Maps Scraper (Playwright/Lightpanda)")
parser.add_argument("--head", action="store_true",
                    help="Run in headed (visible) mode — Chromium only, ignored in Lightpanda mode")
parser.add_argument("--lightpanda", type=str, default=None, metavar="WS_URL",
                    help="Lightpanda CDP WebSocket URL, e.g. ws://127.0.0.1:9222")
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
    "Tiruvarur",
]

# ---------- SCRAPE CATEGORIES ----------
SCRAPE_CATEGORIES = [
    # {
    #     "category": "hotels",
    #     "sub_category": None,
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
# Lightpanda is single-session; force 1 worker in Lightpanda mode
PARALLEL_CITIES = 1 if ARGS.lightpanda else 5
MIN_SPEED_MBPS = 10
NAV_RETRIES = 3
CAPTCHA_COOLDOWN = 300
CAPTCHA_MAX_RETRIES = 3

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
    return psycopg2.connect(**DB_CONFIG)


def init_db():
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
_pause_event.set()
_kill_event = threading.Event()
_scraper_running = True


class ScraperKilled(Exception):
    pass


def check_pause():
    if _kill_event.is_set():
        raise ScraperKilled("Scraper killed by user.")
    if not _pause_event.is_set():
        safe_print("  [PAUSED] Execution paused. Press 'r' to resume or 'k' to kill...")
        while not _pause_event.is_set():
            if _kill_event.is_set():
                raise ScraperKilled("Scraper killed by user.")
            _pause_event.wait(timeout=0.5)


def _keyboard_listener():
    while _scraper_running:
        try:
            line = sys.stdin.readline()
            if not line:
                time.sleep(0.5)
                continue
            cmd = line.strip().lower()
            if cmd == "p" and _pause_event.is_set():
                _pause_event.clear()
                safe_print("\n  *** PAUSING – all workers will pause at the next checkpoint. "
                           "Type 'r' + Enter to resume. ***\n")
            elif cmd == "r" and not _pause_event.is_set():
                _pause_event.set()
                safe_print("\n  *** RESUMING – all workers continuing. ***\n")
            elif cmd == "k":
                _kill_event.set()
                _pause_event.set()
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
    time.sleep(random.uniform(min_s, max_s))


def check_internet_speed(min_mbps=MIN_SPEED_MBPS):
    safe_print("\n  Checking internet connection and speed...")
    try:
        st = speedtest.Speedtest()
        st.get_best_server()
        download_speed = st.download() / 1_000_000
        upload_speed = st.upload() / 1_000_000
        safe_print(f"  Download: {download_speed:.1f} Mbps | Upload: {upload_speed:.1f} Mbps")
        if download_speed < min_mbps:
            safe_print(f"  Internet speed ({download_speed:.1f} Mbps) is below minimum required ({min_mbps} Mbps).")
            safe_print("  Aborting scraper.")
            return False
        safe_print(f"  Internet speed OK ({download_speed:.1f} Mbps >= {min_mbps} Mbps). Proceeding.\n")
        return True
    except Exception as e:
        safe_print(f"  Speedtest failed: {e}")
        # Fallback: simple connectivity check
        import urllib.request
        try:
            urllib.request.urlopen("https://www.google.com", timeout=10)
            safe_print("  Speedtest unavailable but internet is reachable. Proceeding.\n")
            return True
        except Exception:
            safe_print("  No active internet connection detected. Aborting scraper.")
            return False


# ---------- BROWSER MANAGEMENT ----------

def create_browser_context_page(pw):
    """Create a Playwright browser, context, and page.
    Connects to Lightpanda via CDP if --lightpanda is set, otherwise launches Chromium."""
    if ARGS.lightpanda:
        browser = pw.chromium.connect_over_cdp(ARGS.lightpanda)
        # Lightpanda provides a default context; use it as-is
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
    else:
        browser = pw.chromium.launch(
            headless=not ARGS.head,
            args=[
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-extensions",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
        )
        context = browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        )
        page = context.new_page()

        # Apply stealth in native Chromium mode (not needed for Lightpanda)
        if HAS_STEALTH:
            stealth_sync(page)

    return browser, context, page

def ensure_page_alive(context, page):
    """Ensure the page is alive; recreate if closed."""
    try:
        if page.is_closed():
            return context.new_page()
    except Exception:
        return context.new_page()
    return page

# ---------- NAVIGATION ----------

def navigate_with_retry(page, url, city, retries=NAV_RETRIES):
    wait_strategy = "commit" if ARGS.lightpanda else "domcontentloaded"
    for attempt in range(1, retries + 1):
        try:
            page = ensure_page_alive(page.context, page)
            page.goto(url, wait_until=wait_strategy, timeout=60000)
            if ARGS.lightpanda:
                time.sleep(3)
            return True
        except PlaywrightTimeoutError:
            if attempt < retries:
                wait_time = 5 * attempt
                safe_print(f"    [{city}] Navigation timeout (attempt {attempt}/{retries}), "
                           f"retrying in {wait_time}s...")
                time.sleep(wait_time)
            else:
                safe_print(f"    [{city}] Navigation failed after {retries} attempts")
                raise
        except Exception as e:
            if attempt < retries:
                wait_time = 5 * attempt
                safe_print(f"    [{city}] Navigation failed (attempt {attempt}/{retries}): {e}")
                time.sleep(wait_time)
                if ARGS.lightpanda:
                    # If page is closed, recreate
                    page = ensure_page_alive(page.context, page)
            else:
                raise


# ---------- CAPTCHA DETECTION & HANDLING ----------

def detect_captcha(page):
    try:
        content = page.content().lower()
        indicators = [
            "recaptcha", "g-recaptcha", "captcha-form", "captcha_challenge",
            "unusual traffic", "automated queries", "not a robot",
            "verify you are human", "sorry/index",
        ]
        for ind in indicators:
            if ind in content:
                return True

        # Check iframes (reCAPTCHA is often in an iframe)
        for frame in page.frames:
            src = frame.url.lower()
            if "recaptcha" in src or "captcha" in src:
                return True

        title = page.title().lower()
        if any(w in title for w in ["unusual traffic", "captcha", "blocked", "sorry"]):
            return True
    except Exception:
        pass
    return False


def handle_captcha(pw, browser, context, page, city,
                   cooldown=CAPTCHA_COOLDOWN, max_retries=CAPTCHA_MAX_RETRIES):
    """If CAPTCHA detected, wait and retry with a fresh page.
    In Lightpanda mode: only close/recreate the page (not the shared browser).
    In Chromium mode: close browser and reconnect.
    Returns (browser, context, page) — may be new instances."""
    if not detect_captcha(page):
        return browser, context, page

    captcha_url = page.url
    wait_strategy = "commit" if ARGS.lightpanda else "domcontentloaded"

    for attempt in range(1, max_retries + 1):
        safe_print(f"\n  *** [{city}] CAPTCHA detected (attempt {attempt}/{max_retries})! ***")
        safe_print(f"  *** [{city}] Cooling down for {cooldown}s before retrying... ***")

        if ARGS.lightpanda:
            # Lightpanda: only close the page, not the remote browser
            try:
                page.close()
            except Exception:
                pass
        else:
            try:
                browser.close()
            except Exception:
                pass

        time.sleep(cooldown)

        if ARGS.lightpanda:
            # Reuse the existing context, create a fresh page
            page = context.new_page()
        else:
            browser, context, page = create_browser_context_page(pw)

        try:
            page.goto(captcha_url, wait_until=wait_strategy, timeout=60000)
            human_delay(3, 5)

            if not detect_captcha(page):
                safe_print(f"  *** [{city}] CAPTCHA cleared after cooldown! Resuming. ***")
                return browser, context, page
        except Exception as e:
            safe_print(f"  *** [{city}] Error during CAPTCHA retry: {e} ***")

    safe_print(f"  *** [{city}] CAPTCHA not cleared after {max_retries} retries. "
               f"Continuing with fresh page. ***")
    return browser, context, page


# ---------- STAR FILTER ----------

def apply_star_filter(page, star_labels, city):
    try:
        hc_btn = page.locator('xpath=//button[.//span[text()="Hotel class"]]')
        if hc_btn.count() == 0:
            safe_print(f"    [{city}] Hotel class button not found, skipping filter")
            return False

        hc_btn.first.click(force=True)
        human_delay(1.5, 3.0)

        for star in star_labels:
            label = page.locator(f'xpath=//label[text()="{star}"]')
            if label.count() > 0:
                label.first.click(force=True)
                human_delay(0.8, 1.5)
                safe_print(f"    [{city}] Checked {star}")
            else:
                checkbox = page.locator(
                    f'xpath=//div[@role="menuitemcheckbox"]'
                    f'[.//label[text()="{star}"]]//input[@role="checkbox"]'
                )
                if checkbox.count() > 0:
                    checkbox.first.click(force=True)
                    human_delay(0.8, 1.5)
                    safe_print(f"    [{city}] Checked {star} (via input)")

        page.keyboard.press("Escape")
        human_delay(1.5, 3.0)
        safe_print(f"    [{city}] Filter applied: {', '.join(star_labels)}")
        return True
    except Exception as e:
        safe_print(f"    [{city}] Could not apply filters: {e}")
        return False


# ---------- SCROLL & COLLECT ----------

def scroll_and_collect_urls(page):
    try:
        feed = page.locator('div[role="feed"]')
        if feed.count() == 0:
            return []

        last_height = 0
        for _ in range(15):
            page.evaluate("""
                const feed = document.querySelector('div[role="feed"]');
                if (feed) feed.scrollTop = feed.scrollHeight;
            """)
            human_delay(1.5, 3.5)
            new_height = page.evaluate("""
                const feed = document.querySelector('div[role="feed"]');
                return feed ? feed.scrollHeight : 0;
            """)
            if new_height == last_height:
                break
            last_height = new_height
    except Exception:
        pass

    links = page.locator('a[href*="/maps/place/"]')
    unique_urls = []
    seen = set()
    count = links.count()
    for i in range(count):
        href = links.nth(i).get_attribute("href")
        if href and "/maps/place/" in href and href not in seen:
            seen.add(href)
            unique_urls.append(href)
    return unique_urls


# ---------- EXTRACT PLACE DETAILS ----------

def _extract_from_page(page, city):
    """Extract place details from the currently loaded page."""
    try:
        page.wait_for_selector("h1", timeout=15000)
        name = page.locator("h1").first.inner_text().strip()

        # Wait for info buttons to load
        try:
            page.wait_for_selector('div[role="main"] button[data-item-id]', timeout=15000)
            time.sleep(1)
        except Exception:
            time.sleep(2)

        info_buttons = page.locator('div[role="main"] button[data-item-id]')
        btn_count = info_buttons.count()

        # Pre-fetch button metadata
        buttons_data = []
        for i in range(btn_count):
            btn = info_buttons.nth(i)
            try:
                did = btn.get_attribute("data-item-id") or ""
                aria = btn.get_attribute("aria-label") or ""
                text = ""
                try:
                    text = btn.inner_text(timeout=3000)
                except Exception:
                    pass
                buttons_data.append({
                    "element": btn, "data_item_id": did,
                    "aria_label": aria, "text": text,
                })
            except Exception:
                continue

        # --- Address ---
        address = ""
        for bd in buttons_data:
            if "address" in bd["data_item_id"].lower():
                address = bd["aria_label"]
                if address.lower().startswith("address:"):
                    address = address[8:].strip()
                if not address:
                    address = bd["text"].strip()
                if address:
                    break

        # --- Phone ---
        phone = ""
        for bd in buttons_data:
            if "phone" in bd["data_item_id"].lower():
                phone = bd["aria_label"]
                if phone.lower().startswith("phone:"):
                    phone = phone[6:].strip()
                if not phone:
                    phone = bd["text"].strip()
                if phone:
                    break
        if not phone:
            tel_links = page.locator('a[href^="tel:"]')
            if tel_links.count() > 0:
                phone = (tel_links.first.get_attribute("href") or "").replace("tel:", "").strip()

        # --- Website ---
        website = ""
        for bd in buttons_data:
            did = bd["data_item_id"].lower()
            if "authority" in did or "website" in did:
                website = bd["aria_label"]
                if website.lower().startswith("website:"):
                    website = website[8:].strip()
                if not website:
                    anchors = bd["element"].locator("a[href]")
                    if anchors.count() > 0:
                        website = anchors.first.get_attribute("href") or ""
                if not website:
                    website = bd["text"].strip()
                if website:
                    break
        if not website:
            auth_links = page.locator('a[data-item-id="authority"]')
            if auth_links.count() > 0:
                website = auth_links.first.get_attribute("href") or ""

        # --- Email ---
        email = ""
        try:
            mailto = page.locator('a[href^="mailto:"]')
            if mailto.count() > 0:
                email = (mailto.first.get_attribute("href") or "").replace("mailto:", "").strip()
            if not email:
                body_text = page.locator("body").inner_text(timeout=5000)
                email_match = re.search(
                    r'[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}', body_text
                )
                if email_match:
                    email = email_match.group(0)
        except Exception:
            pass

        # --- State from address ---
        state = ""
        if address:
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

        # --- Sub-category / place type ---
        sub_category = ""
        try:
            cat_btn = page.locator('div[role="main"] button[jsaction*="category"]')
            if cat_btn.count() > 0:
                sub_category = cat_btn.first.inner_text(timeout=3000).strip()
        except Exception:
            pass

        # --- Star rating ---
        star_rating = None
        try:
            star_els = page.locator(
                'xpath=//div[@role="main"]//span[contains(text(),"-star")]'
                ' | //div[@role="main"]//span[contains(text(),"star hotel")]'
                ' | //div[@role="main"]//*[contains(@aria-label,"star")]'
            )
            for i in range(star_els.count()):
                el = star_els.nth(i)
                txt = ((el.inner_text(timeout=2000) or "") + " " +
                       (el.get_attribute("aria-label") or "")).lower()
                m = re.search(r'(\d)\s*[-\u2011]?\s*star', txt)
                if m:
                    star_rating = int(m.group(1))
                    break
        except Exception:
            pass
        if star_rating is None:
            try:
                subtitle = page.locator(
                    'div[role="main"] button[jsaction*="category"],'
                    ' div[role="main"] span.fontBodyMedium'
                )
                for i in range(subtitle.count()):
                    el = subtitle.nth(i)
                    txt = ((el.inner_text(timeout=2000) or "") + " " +
                           (el.get_attribute("aria-label") or "")).lower()
                    m = re.search(r'(\d)\s*[-\u2011]?\s*star', txt)
                    if m:
                        star_rating = int(m.group(1))
                        break
            except Exception:
                pass

        # Fallback: extract name from URL if empty
        if not name:
            try:
                url = page.url
                url_match = re.search(r"/maps/place/([^/]+?)(?:/data=|/@|\?|$)", url)
                if url_match:
                    from urllib.parse import unquote
                    name = unquote(url_match.group(1).replace("+", " ")).strip()
            except Exception:
                pass

        return {
            "name": name, "address": address, "phone": phone,
            "star_rating": star_rating, "email": email, "website": website,
            "state": state, "sub_category": sub_category,
        }
    except Exception as e:
        safe_print(f"    [{city}] Extract error: {e}")
        return None


# ---------- SCRAPE HOTEL/PLACE DETAILS ----------

def scrape_place_details(pw, browser, context, page, urls, city):
    """Visit each place URL sequentially and extract details.
    Returns (results, browser, context, page).
    The browser/context/page may change if a CAPTCHA forces a session reset."""
    results = []
    total = len(urls)
    if total == 0:
        return results, browser, context, page

    for i, url in enumerate(urls, 1):
        check_pause()
        try:
            page = ensure_page_alive(context, page)
            navigate_with_retry(page, url, city)
            human_delay(1, 2)

            if detect_captcha(page):
                browser, context, page = handle_captcha(pw, browser, context, page, city)
                page = ensure_page_alive(context, page)
                navigate_with_retry(page, url, city)
                human_delay(1, 2)

            data = _extract_from_page(page, city)

            if data is None:
                safe_print(f"    [{city}] [{i}/{total}] Retrying...")
                try:
                    page = ensure_page_alive(context, page)
                    wait_strategy = "commit" if ARGS.lightpanda else "domcontentloaded"
                    page.goto(url, wait_until=wait_strategy, timeout=60000)
                    time.sleep(2)
                    data = _extract_from_page(page, city)
                except Exception:
                    pass

            if data:
                data["url"] = url
                results.append(data)
                safe_print(f"    [{city}] [{i}/{total}] {data['name']} | "
                           f"{data.get('address', '')[:50]} | {data.get('phone', '')}")
            else:
                safe_print(f"    [{city}] [{i}/{total}] Failed to extract")
        except ScraperKilled:
            raise
        except Exception as e:
            safe_print(f"    [{city}] [{i}/{total}] Error: {e}")

    return results, browser, context, page


# ---------- FILTER-AWARE SCRAPING ----------

def check_filters_available(pw, browser, context, page, city):
    """Navigate to hotel search and check if the Hotel class filter exists.
    Returns (has_filters, browser, context, page)."""
    query = f"hotels in {city}"
    navigate_with_retry(page, f"https://www.google.com/maps/search/{query.replace(' ', '+')}", city)
    human_delay(2, 4)

    browser, context, page = handle_captcha(pw, browser, context, page, city)

    try:
        page.wait_for_selector('div[role="feed"]', timeout=30000)
    except Exception:
        time.sleep(10)
        if detect_captcha(page):
            browser, context, page = handle_captcha(pw, browser, context, page, city)

    hc_btn = page.locator('xpath=//button[.//span[text()="Hotel class"]]')
    return hc_btn.count() > 0, browser, context, page


def scrape_with_filter(pw, browser, context, page, city, star_labels):
    """Navigate to hotel search, apply star filter, scroll, and scrape all results.
    Returns (results, browser, context, page)."""
    query = f"hotels in {city}"
    navigate_with_retry(page, f"https://www.google.com/maps/search/{query.replace(' ', '+')}", city)
    human_delay(2, 4)

    browser, context, page = handle_captcha(pw, browser, context, page, city)

    try:
        page.wait_for_selector('div[role="feed"]', timeout=30000)
    except Exception:
        time.sleep(10)
        if detect_captcha(page):
            browser, context, page = handle_captcha(pw, browser, context, page, city)
            try:
                page.wait_for_selector('div[role="feed"]', timeout=30000)
            except Exception:
                pass

    if star_labels:
        apply_star_filter(page, star_labels, city)
        human_delay(1.5, 3.0)

    urls = scroll_and_collect_urls(page)
    return scrape_place_details(pw, browser, context, page, urls, city)


def scrape_no_filter(pw, browser, context, page, city, search_query):
    """Navigate to a search query, scroll, and scrape all results (no star filter).
    Returns (results, browser, context, page)."""
    navigate_with_retry(
        page, f"https://www.google.com/maps/search/{search_query.replace(' ', '+')}", city
    )
    human_delay(2, 4)

    browser, context, page = handle_captcha(pw, browser, context, page, city)

    try:
        page.wait_for_selector('div[role="feed"]', timeout=30000)
    except Exception:
        time.sleep(10)
        if detect_captcha(page):
            browser, context, page = handle_captcha(pw, browser, context, page, city)
            try:
                page.wait_for_selector('div[role="feed"]', timeout=30000)
            except Exception:
                pass

    urls = scroll_and_collect_urls(page)
    return scrape_place_details(pw, browser, context, page, urls, city)


# ---------- DOCX EXPORT ----------

def save_docx(data, filepath, title=None):
    doc = Document()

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
        doc.add_paragraph("No places found.")
        doc.save(filepath)
        return filepath

    COLS = 3
    NAME_SIZE = Pt(14)
    DETAIL_SIZE = Pt(12)
    total_rows = (len(data) + COLS - 1) // COLS

    table = doc.add_table(rows=total_rows, cols=COLS)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"

    page_width = doc.sections[0].page_width - doc.sections[0].left_margin - doc.sections[0].right_margin
    col_width = page_width // COLS
    for row in table.rows:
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

            if h.get("address"):
                addr_run = p.add_run(f"\n\n{h['address']}")
                addr_run.font.size = DETAIL_SIZE
            if h.get("phone"):
                phone_run = p.add_run(f"\n\n\U0001F4DE {h['phone']}")
                phone_run.font.size = DETAIL_SIZE
            index += 1

    doc.save(filepath)
    return filepath


# ---------- CITY PROCESSORS ----------

def process_city_category(city, city_index, total_cities, cat_cfg, max_retries=3):
    """Process a single city for a generic (non-hotel) category."""
    label = cat_cfg["sub_category"] or cat_cfg["category"]
    scrape_sub = cat_cfg.get("scrape_sub_category", False)
    safe_print(f"\n{'='*60}")
    safe_print(f"  [{city_index}/{total_cities}] Processing {label}: {city}")
    safe_print(f"{'='*60}")

    for attempt in range(1, max_retries + 1):
        check_pause()
        browser = None
        try:
            with sync_playwright() as pw:
                browser, context, page = create_browser_context_page(pw)
                try:
                    city_dir = os.path.join(cat_cfg["output_dir"], city)
                    os.makedirs(city_dir, exist_ok=True)

                    search_query = cat_cfg["search_query"].format(city=city)
                    safe_print(f"\n  [{city}] Scraping {label} ---")
                    results, browser, context, page = scrape_no_filter(
                        pw, browser, context, page, city, search_query
                    )
                    safe_print(f"  [{city}] Found {len(results)} {label}")

                    filepath = os.path.join(city_dir, cat_cfg["docx_filename"])
                    save_docx(results, filepath, title=f"{label.title()} in {city}")
                    safe_print(f"  [{city}] Saved {len(results)} {label} -> {filepath}")

                    if scrape_sub:
                        by_sub = {}
                        for h in results:
                            sc = h.get("sub_category", "") or ""
                            by_sub.setdefault(sc, []).append(h)
                        for sc, items in by_sub.items():
                            save_to_db(items, city, None,
                                       sub_category=sc,
                                       category=cat_cfg["category"])
                            safe_print(f"  [{city}] Saved {len(items)} -> sub_category='{sc}'")
                        for sc, items in by_sub.items():
                            if sc:
                                sc_filename = sc.lower().replace(" ", "_") + ".docx"
                                sc_path = os.path.join(city_dir, sc_filename)
                                save_docx(items, sc_path, title=f"{sc} in {city}")
                    else:
                        save_to_db(results, city, None,
                                   sub_category=cat_cfg["sub_category"],
                                   category=cat_cfg["category"])
                    safe_print(f"  [{city}] Saved {len(results)} {label} to DB")
                    safe_print(f"\n  [{city}] DONE ({label})")
                    return  # success
                finally:
                    try:
                        if ARGS.lightpanda:
                            page.close()  # only close the page, not the remote browser
                        else:
                            browser.close()
                    except Exception:
                        pass
        except ScraperKilled:
            raise
        except Exception as e:
            if attempt < max_retries:
                safe_print(f"  [{city}] Error (attempt {attempt}/{max_retries}): {e}. Retrying...")
                human_delay(3, 6)
            else:
                safe_print(f"  [{city}] FAILED after {max_retries} attempts ({label}): {e}")


def process_city_hotels(city, city_index, total_cities, cat_cfg, max_retries=3):
    """Process a single city for hotel scraping with star-level filtering."""
    safe_print(f"\n{'='*60}")
    safe_print(f"  [{city_index}/{total_cities}] Processing Hotels: {city}")
    safe_print(f"{'='*60}")

    for attempt in range(1, max_retries + 1):
        check_pause()
        browser = None
        try:
            with sync_playwright() as pw:
                browser, context, page = create_browser_context_page(pw)
                try:
                    browser, context, page = _process_city_hotels_inner(
                        pw, browser, context, page, city, cat_cfg
                    )
                    return  # success
                finally:
                    try:
                        if ARGS.lightpanda:
                            page.close()
                        else:
                            browser.close()
                    except Exception:
                        pass
        except ScraperKilled:
            raise
        except Exception as e:
            if attempt < max_retries:
                safe_print(f"  [{city}] Session error (attempt {attempt}/{max_retries}): {e}. Retrying...")
                human_delay(3, 6)
            else:
                safe_print(f"  [{city}] FAILED after {max_retries} attempts: {e}")


def _process_city_hotels_inner(pw, browser, context, page, city, cat_cfg):
    """Inner logic for hotel scraping with star filters.
    Returns (browser, context, page)."""
    city_dir = os.path.join(cat_cfg["output_dir"], city)
    os.makedirs(city_dir, exist_ok=True)

    star_data = {}

    filter_ok, browser, context, page = check_filters_available(
        pw, browser, context, page, city
    )

    if filter_ok:
        # --- FILTER MODE ---
        for star in STAR_LEVELS:
            check_pause()
            label = f"{star}-star"
            safe_print(f"\n  [{city}] Scraping {label} hotels ---")
            hotels, browser, context, page = scrape_with_filter(
                pw, browser, context, page, city, [label]
            )
            star_data[star] = hotels
            safe_print(f"  [{city}] Found {len(hotels)} {label} hotels")

            filepath = os.path.join(city_dir, f"{star}_star_hotels.docx")
            save_docx(hotels, filepath, title=f"{star}-Star Hotels in {city}")
            save_to_db(hotels, city, star, sub_category=f"{star}-Star")
            safe_print(f"  [{city}] Saved {len(hotels)} {label} hotels to DB")

        # All hotels (no filter)
        safe_print(f"\n  [{city}] Scraping ALL hotels ---")
        all_hotels, browser, context, page = scrape_with_filter(
            pw, browser, context, page, city, []
        )

        # Save "Others"
        starred_names = set()
        for star_hotels in star_data.values():
            for h in star_hotels:
                starred_names.add(h["name"])
        others = [h for h in all_hotels if h["name"] not in starred_names]
        if others:
            save_to_db(others, city, None, sub_category="Others")
            safe_print(f"  [{city}] Saved {len(others)} 'Others' hotels to DB")
    else:
        # --- FALLBACK MODE: no filters available ---
        safe_print(f"  [{city}] Filters not available — scraping ALL hotels, "
                    f"categorizing by detail page star rating")
        all_hotels, browser, context, page = scrape_with_filter(
            pw, browser, context, page, city, []
        )

        for h in all_hotels:
            sr = h.get("star_rating")
            if sr and sr in STAR_LEVELS:
                star_data.setdefault(sr, []).append(h)
            else:
                star_data.setdefault(0, []).append(h)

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

    # All hotels document
    filepath_all = os.path.join(city_dir, "all_hotels.docx")
    save_docx(all_hotels, filepath_all, title=f"All Hotels in {city}")
    safe_print(f"  [{city}] Saved all hotels ({len(all_hotels)} hotels) -> {filepath_all}")

    safe_print(f"\n  [{city}] DONE")
    return browser, context, page


# ---------- MAIN ----------

def run_scraper():
    global _scraper_running
    if not check_internet_speed():
        return
    init_db()
    total = len(CITIES)

    _scraper_running = True
    kb_thread = threading.Thread(target=_keyboard_listener, daemon=True)
    kb_thread.start()
    safe_print("  Type 'p' + Enter to PAUSE, 'r' + Enter to RESUME, "
               "'k' + Enter to KILL, 's' + Enter for STATUS.\n")

    if ARGS.lightpanda:
        safe_print(f"  Mode: Lightpanda (CDP endpoint: {ARGS.lightpanda})")
    else:
        safe_print(f"  Mode: Playwright Chromium ({'headed' if ARGS.head else 'headless'})")
    safe_print("")

    for cat_cfg in SCRAPE_CATEGORIES:
        label = cat_cfg["sub_category"] or cat_cfg["category"]

        safe_print(f"\n{'#'*60}")
        safe_print(f"  Processing {total} cities ({label.upper()}) "
                   f"with {PARALLEL_CITIES} parallel workers")
        safe_print(f"{'#'*60}")

        start_time = time.time()
        completed_count = 0
        count_lock = threading.Lock()

        if cat_cfg["use_star_filter"]:
            worker_fn = lambda city, idx, tot: process_city_hotels(city, idx, tot, cat_cfg)
        else:
            worker_fn = lambda city, idx, tot: process_city_category(city, idx, tot, cat_cfg)

        with ThreadPoolExecutor(max_workers=PARALLEL_CITIES) as executor:
            futures = {
                executor.submit(worker_fn, city, i + 1, total): city
                for i, city in enumerate(CITIES)
            }
            for future in as_completed(futures):
                city_name = futures[future]
                try:
                    future.result()
                except ScraperKilled:
                    safe_print(f"  [{city_name}] Stopped (killed by user).")
                except Exception as e:
                    safe_print(f"  [{city_name}] Thread error ({label}): {e}")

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

    _scraper_running = False


if __name__ == "__main__":
    run_scraper()
