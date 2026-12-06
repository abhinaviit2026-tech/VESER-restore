"""Check that the local VESER UI actually renders, not just serves HTML."""

from __future__ import annotations

from playwright.sync_api import sync_playwright


def main() -> None:
    errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            headless=True,
        )
        try:
            page = browser.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle", timeout=20000)
            page.wait_for_timeout(1000)
            root_text = page.locator("#root").inner_text().strip()
            print(f"title={page.title()} root_chars={len(root_text)}")
            for error in errors[:5]:
                print(f"page_error={error}")
            if errors or not root_text:
                raise SystemExit(1)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
