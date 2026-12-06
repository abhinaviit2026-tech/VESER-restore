"""Check that the real desktop UI opens Atlas and renders OpenFreeMap tiles."""
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    failures = []
    map_requests = []
    page.on("request", lambda request: map_requests.append(request.url) if "openfreemap" in request.url else None)
    page.on("response", lambda response: failures.append(f"{response.status} {response.url}") if response.status >= 400 and "openfreemap" in response.url else None)
    page.on("console", lambda message: failures.append(f"console: {message.text}") if message.type == "error" else None)
    page.goto("http://127.0.0.1:5173", wait_until="domcontentloaded", timeout=30000)
    page.get_by_role("button", name="Atlas Maps").click()
    page.locator(".atlas-page canvas.maplibregl-canvas").wait_for(timeout=30000)
    page.locator('.maplibregl-ctrl-attrib').get_by_text('OpenFreeMap').wait_for(timeout=15000)
    page.wait_for_timeout(1000)
    assert page.locator(".atlas-brand").inner_text().startswith("VESPER ATLAS")
    assert page.locator(".atlas-map .maplibregl-control-container").count() == 1
    assert page.locator(".atlas-map canvas").count() >= 1
    assert len(map_requests) >= 5
    output = ROOT / "runtime" / "atlas-smoke.png"
    output.parent.mkdir(exist_ok=True)
    page.screenshot(path=str(output), full_page=True)
    print(f"OpenFreeMap requests: {len(map_requests)}")
    if failures:
        print("Map errors:", *failures[:10], sep="\n")
    print(f"Atlas canvas rendered: {output}")
    browser.close()
