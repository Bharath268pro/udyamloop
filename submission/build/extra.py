"""Extra Academy screenshots, reusing the signed-in demo session."""
from playwright.sync_api import sync_playwright
BASE = "http://127.0.0.1:8790"
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    ctx = b.new_context(viewport={"width": 412, "height": 915}, device_scale_factor=2, storage_state="state.json")
    page = ctx.new_page()
    for i, (path, name) in enumerate([("/academy/1/lesson/1", "academy-lesson"), ("/academy/1/simulation", "academy-sim"), ("/academy/1/cases", "academy-cases")]):
        page.goto(BASE + path); page.wait_for_load_state("networkidle")
        page.add_style_tag(content="nav.tabs{display:none !important}"); page.wait_for_timeout(300)
        page.screenshot(path=f"shots/{30+i}-{name}.png", full_page=True)
    b.close()
