"""Exercise the approved frontend journey in headless Chrome and save QA screenshots."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from urllib.request import urlopen

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as expected
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support.ui import Select

ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:8765"
CHROME_PATHS = (
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
)


def main() -> None:
    browser = next((path for path in CHROME_PATHS if path.is_file()), None)
    if browser is None:
        raise RuntimeError("Chrome or Edge is required for the frontend browser smoke test.")

    qa_root = Path(tempfile.mkdtemp(prefix="before-you-promise-ui-qa-"))
    data_dir = qa_root / "data"
    screenshots = qa_root / "screenshots"
    data_dir.mkdir()
    screenshots.mkdir()
    model_artifact_dir = _authorized_test_artifact(qa_root)
    environment = {
        **os.environ,
        "BYP_DATA_DIR": str(data_dir),
        "BYP_MODEL_ARTIFACT_DIR": str(model_artifact_dir),
    }
    server = subprocess.Popen(
        [
            str(ROOT / ".venv" / "Scripts" / "python.exe"),
            "-m",
            "uvicorn",
            "backend.app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8765",
        ],
        cwd=ROOT,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        _wait_for_server()
        results = _run_browser(browser, screenshots)
        print(f"Screenshots: {screenshots}")
        print(json.dumps(results, indent=2))
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=5)


def _wait_for_server() -> None:
    for _attempt in range(60):
        try:
            with urlopen(f"{URL}/api/v1/health", timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("The frontend smoke-test server did not become ready.")


def _run_browser(browser: Path, screenshots: Path) -> dict[str, object]:
    options = Options()
    options.binary_location = str(browser)
    options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--window-size=1600,1280")
    options.set_capability("goog:loggingPrefs", {"browser": "ALL"})

    driver = webdriver.Chrome(options=options)
    wait = WebDriverWait(driver, 40)
    results: dict[str, object] = {}
    try:
        driver.get(URL)
        wait.until(
            expected.text_to_be_present_in_element(
                (By.TAG_NAME, "body"), "Upload Production Spreadsheet"
            )
        )
        driver.find_element(By.TAG_NAME, "body").send_keys(Keys.TAB)
        results["first_keyboard_target"] = driver.execute_script(
            "return document.activeElement.textContent.trim()"
        )

        file_input = driver.find_element(By.ID, "production-file")
        file_input.send_keys(str(ROOT / "data" / "demo" / "production_jobs.csv"))
        wait.until(
            expected.text_to_be_present_in_element(
                (By.TAG_NAME, "body"), "Check New Order"
            )
        )
        wait.until(
            expected.text_to_be_present_in_element(
                (By.CSS_SELECTOR, ".production-card"), "3"
            )
        )
        driver.execute_script("document.activeElement.blur()")
        driver.save_screenshot(str(screenshots / "overview.png"))
        results["overview_active_orders"] = driver.find_elements(
            By.CSS_SELECTOR, ".production-stat__value"
        )[1].text

        driver.find_element(By.CSS_SELECTOR, '[data-action="primary-overview"]').click()
        wait.until(
            expected.text_to_be_present_in_element(
                (By.TAG_NAME, "h1"), "Can you safely promise this order?"
            )
        )
        driver.save_screenshot(str(screenshots / "request.png"))
        driver.find_element(By.CSS_SELECTOR, '#order-form button[type="submit"]').click()
        wait.until(expected.visibility_of_element_located((By.CLASS_NAME, "form-error-summary")))
        results["inline_validation_fields"] = sorted(
            element.get_attribute("id")
            for element in driver.find_elements(By.CSS_SELECTOR, '[aria-invalid="true"]')
        )
        driver.find_element(By.ID, "quantity").send_keys("500")
        driver.execute_script(
            "const el=document.querySelector('#requested_due_date');"
            "el.value='2026-08-18';"
            "el.dispatchEvent(new Event('change',{bubbles:true}));"
        )
        driver.find_element(By.CSS_SELECTOR, "#advanced-details > summary").click()
        driver.find_element(By.CSS_SELECTOR, '#order-form button[type="submit"]').click()

        wait.until(
            expected.text_to_be_present_in_element(
                (By.TAG_NAME, "h1"), "You can take this order"
            )
        )
        results["decision"] = driver.find_element(By.TAG_NAME, "h1").text
        results["technical_collapsed"] = not bool(
            driver.find_element(By.CSS_SELECTOR, ".technical-details").get_attribute(
                "open"
            )
        )
        results["recommendation"] = driver.find_element(
            By.ID, "recommendation-title"
        ).text
        driver.save_screenshot(str(screenshots / "result.png"))

        driver.set_window_size(390, 844)
        driver.save_screenshot(str(screenshots / "result-mobile.png"))
        results["horizontal_overflow_mobile"] = driver.execute_script(
            "return document.documentElement.scrollWidth > "
            "document.documentElement.clientWidth"
        )
        driver.set_window_size(1600, 1280)

        compare = driver.find_element(
            By.CSS_SELECTOR, '[data-action="toggle-alternatives"]'
        )
        compare.click()
        wait.until(expected.visibility_of_element_located((By.ID, "alternatives-panel")))
        results["alternative_cards"] = len(
            driver.find_elements(By.CSS_SELECTOR, ".alternative-card")
        )
        driver.find_element(By.CSS_SELECTOR, ".technical-details > summary").click()
        results["technical_open_after_click"] = bool(
            driver.find_element(By.CSS_SELECTOR, ".technical-details").get_attribute(
                "open"
            )
        )

        _start_new_check(driver, wait)
        _submit_order(
            driver,
            wait,
            quantity="500",
            due_date="2026-08-21",
        )
        wait.until(
            expected.text_to_be_present_in_element(
                (By.TAG_NAME, "h1"), "This order is safe to promise."
            )
        )
        results["safe_state"] = driver.find_element(By.TAG_NAME, "h1").text
        results["safe_has_approval_action"] = len(
            driver.find_elements(By.CSS_SELECTOR, '[data-action="accept-result"]')
        ) == 1

        _start_new_check(driver, wait)
        _submit_order(
            driver,
            wait,
            quantity="480",
            due_date="2026-08-25",
            workcenter="M2",
        )
        wait.until(
            expected.text_to_be_present_in_element(
                (By.TAG_NAME, "h1"), "Review this result before making a promise."
            )
        )
        results["low_confidence_state"] = driver.find_element(By.TAG_NAME, "h1").text
        results["low_confidence_has_approval_action"] = bool(
            driver.find_elements(By.CSS_SELECTOR, '[data-action="accept-result"]')
        )

        _start_new_check(driver, wait)
        _submit_order(
            driver,
            wait,
            quantity="100000",
            due_date="2026-08-18",
        )
        wait.until(
            expected.text_to_be_present_in_element(
                (By.TAG_NAME, "h1"), "Don't promise this date."
            )
        )
        results["do_not_promise_state"] = driver.find_element(By.TAG_NAME, "h1").text
        results["do_not_promise_has_approval_action"] = bool(
            driver.find_elements(By.CSS_SELECTOR, '[data-action="accept-result"]')
        )
        results["severe_console_errors"] = [
            entry["message"]
            for entry in driver.get_log("browser")
            if entry["level"] == "SEVERE"
        ]
    finally:
        driver.quit()

    expected_results = {
        "first_keyboard_target": "Skip to main content",
        "overview_active_orders": "3",
        "inline_validation_fields": ["quantity", "requested_due_date"],
        "technical_collapsed": True,
        "recommendation": "Split the delivery",
        "horizontal_overflow_mobile": False,
        "alternative_cards": 2,
        "technical_open_after_click": True,
        "safe_state": "This order is safe to promise.",
        "safe_has_approval_action": True,
        "low_confidence_state": "Review this result before making a promise.",
        "low_confidence_has_approval_action": False,
        "do_not_promise_state": "Don't promise this date.",
        "do_not_promise_has_approval_action": False,
        "severe_console_errors": [],
    }
    mismatches = {
        key: {"expected": expected_value, "actual": results.get(key)}
        for key, expected_value in expected_results.items()
        if results.get(key) != expected_value
    }
    if mismatches:
        raise AssertionError(f"Frontend smoke-test mismatches: {mismatches}")
    return results


def _start_new_check(driver: webdriver.Chrome, wait: WebDriverWait) -> None:
    driver.find_element(By.CSS_SELECTOR, '[data-action="new-check"]').click()
    wait.until(
        expected.text_to_be_present_in_element(
            (By.TAG_NAME, "h1"), "Can you safely promise this order?"
        )
    )


def _submit_order(
    driver: webdriver.Chrome,
    wait: WebDriverWait,
    *,
    quantity: str,
    due_date: str,
    workcenter: str | None = None,
) -> None:
    driver.find_element(By.ID, "quantity").send_keys(quantity)
    driver.execute_script(
        "const el=document.querySelector('#requested_due_date');"
        f"el.value='{due_date}';"
        "el.dispatchEvent(new Event('change',{bubbles:true}));"
    )
    if workcenter is not None:
        driver.find_element(By.CSS_SELECTOR, "#advanced-details > summary").click()
        Select(driver.find_element(By.ID, "workcenter")).select_by_value(workcenter)
    driver.find_element(By.CSS_SELECTOR, '#order-form button[type="submit"]').click()
    wait.until(
        lambda browser: "Checking production..." not in browser.find_element(
            By.TAG_NAME, "body"
        ).text
    )


def _authorized_test_artifact(qa_root: Path) -> Path:
    source = ROOT / "ai" / "artifacts" / "processing_time_v1"
    target = qa_root / "authorized-test-model"
    shutil.copytree(source, target)
    policy = {
        "automatic_commitment_allowed": True,
        "authorization_reason": "Authorized only for the browser smoke test.",
    }
    for filename in ("reproducibility_metadata.json", "uncertainty_calibration.json"):
        path = target / filename
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["decision_policy"] = policy
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return target


if __name__ == "__main__":
    main()
