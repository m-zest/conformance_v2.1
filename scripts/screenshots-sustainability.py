"""Screenshots of the sustainability pages, in light and dark mode, from a running console.

Run on the server, against the real installation (no demo data needed):

    docker run --rm --network host -v "$PWD:/work" -w /work \
      -e CONSOLE_URL=http://localhost:8080 -e ADMIN_EMAIL -e ADMIN_PASSWORD \
      mcr.microsoft.com/playwright/python:v1.49.0-jammy python scripts/screenshots-sustainability.py

The images are written to docs/screenshots/sustainability/.
"""
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = os.environ.get("CONSOLE_URL", "http://localhost:8080").rstrip("/")
EMAIL = os.environ.get("ADMIN_EMAIL", "")
PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
OUT = Path("docs/screenshots/sustainability")


def main() -> int:
    if not EMAIL or not PASSWORD:
        print("Set ADMIN_EMAIL and ADMIN_PASSWORD (they are in .env).")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for theme in ("light", "dark"):
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, color_scheme=theme)
            ctx.add_init_script(f"try {{ localStorage.setItem('conformance-theme', '{theme}') }} catch (e) {{}}")
            page = ctx.new_page()
            page.goto(URL + "/")
            page.fill("input[type=email]", EMAIL)
            page.fill("input[type=password]", PASSWORD)
            page.click("button.btn.primary")
            page.wait_for_selector("text=Overview", timeout=20000)

            def shot(path: str, name: str, wait: str) -> None:
                page.goto(URL + path)
                page.wait_for_selector(wait, timeout=20000)
                page.wait_for_timeout(1500)
                page.screenshot(path=str(OUT / f"{name}-{theme}.png"), full_page=True)
                print("wrote", OUT / f"{name}-{theme}.png")

            shot("/sustainability", "sustainability", "text=Energy use and greenhouse-gas emissions")
            shot("/sustainability?by=model", "sustainability-by-model", "text=Breakdown")
            shot("/sustainability/method", "methodology", "text=Using the figures in climate reporting")
            shot("/", "overview", "text=Energy and emissions")
            shot("/settings", "settings", "text=Sustainability")
            page.goto(URL + "/activity?range=30d&impact_method=any")
            rows = page.locator("table tbody tr")
            if rows.count():
                rows.first.click()
                page.wait_for_selector("text=Energy and emissions", timeout=20000)
                page.wait_for_timeout(800)
                page.screenshot(path=str(OUT / f"request-detail-{theme}.png"))
                print("wrote", OUT / f"request-detail-{theme}.png")
            else:
                print("No requests with figures yet: send a few chat messages first.")
            ctx.close()
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
