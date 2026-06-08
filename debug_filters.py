"""Debug script to find Google Maps filter elements for hotel search."""
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager
import time

options = webdriver.ChromeOptions()
options.add_argument("--start-maximized")
options.add_argument("--disable-blink-features=AutomationControlled")
options.add_experimental_option("excludeSwitches", ["enable-automation"])
options.add_experimental_option("useAutomationExtension", False)

driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)
driver.execute_cdp_cmd(
    "Page.addScriptToEvaluateOnNewDocument",
    {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"},
)
wait = WebDriverWait(driver, 30)

driver.get("https://www.google.com/maps/search/hotels+in+Coimbatore")

try:
    wait.until(EC.presence_of_element_located((By.XPATH, '//div[@role="feed"]')))
except Exception:
    time.sleep(10)

time.sleep(5)

print("=" * 60)
print("Clicking 'Hotel class' button...")
print("=" * 60)

# Find and click Hotel class button
hc_buttons = driver.find_elements(By.XPATH, '//button[.//span[text()="Hotel class"]]')
print(f"Found {len(hc_buttons)} Hotel class button(s)")
if hc_buttons:
    hc_buttons[0].click()
    time.sleep(3)

    print("\nAfter clicking Hotel class, dumping checkboxes and interactive elements:")
    print("-" * 60)

    # Check for menuitemcheckbox
    cbs = driver.find_elements(By.XPATH, '//*[@role="checkbox" or @role="menuitemcheckbox" or @role="option"]')
    for i, cb in enumerate(cbs):
        text = cb.text.strip().replace("\n", " | ")
        label = cb.get_attribute("aria-label") or ""
        checked = cb.get_attribute("aria-checked") or ""
        tag = cb.tag_name
        print(f"  [{i}] <{tag}> role='{cb.get_attribute('role')}' text='{text}' aria-label='{label}' checked={checked}")

    print("\nAll elements with 'star' in text (after dropdown open):")
    print("-" * 60)
    star_els = driver.find_elements(By.XPATH, '//*[contains(text(),"star")]')
    for i, el in enumerate(star_els):
        text = el.text.strip()[:100].replace("\n", " | ")
        tag = el.tag_name
        role = el.get_attribute("role") or ""
        classes = el.get_attribute("class") or ""
        parent_tag = el.find_element(By.XPATH, "..").tag_name if el.find_elements(By.XPATH, "..") else ""
        parent_role = ""
        try:
            parent_role = el.find_element(By.XPATH, "..").get_attribute("role") or ""
        except:
            pass
        print(f"  [{i}] <{tag}> role='{role}' class='{classes[:50]}' parent=<{parent_tag} role='{parent_role}'> text='{text}'")

    print("\nAll <li> or <a> elements in visible dropdown:")
    print("-" * 60)
    lis = driver.find_elements(By.XPATH, '//li | //a[@role]')
    for i, li in enumerate(lis):
        text = li.text.strip()[:80].replace("\n", " | ")
        if text:
            role = li.get_attribute("role") or ""
            checked = li.get_attribute("aria-checked") or ""
            print(f"  [{i}] <{li.tag_name}> role='{role}' checked='{checked}' text='{text}'")

input("\nPress Enter to close browser...")
driver.quit()
