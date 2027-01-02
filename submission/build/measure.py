"""Find where headings sit (CSS px) on the Settings and Library pages, in English."""
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    ctx = b.new_context(viewport={"width": 412, "height": 915}, storage_state="state.json")
    page = ctx.new_page()
    page.goto("http://127.0.0.1:8790/settings")
    page.click("button[name=language][value=en]"); page.wait_for_load_state()
    page.goto("http://127.0.0.1:8790/settings")
    print(page.evaluate("() => [...document.querySelectorAll('h1,h2,h3,summary')].map(h => h.innerText.trim().slice(0,40) + ' @' + Math.round(h.getBoundingClientRect().top + scrollY)).join('\\n')"))
    b.close()
