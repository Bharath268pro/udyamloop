"""Walk through UdyamiSaathi as an invented owner and save a full-page screenshot of each feature.

Runs against the local demo copy (port 8790, its own demo.db). All people and figures are invented.
Usage: python capture.py   -> shots/NN-name.png and shots/log.txt
"""
from __future__ import annotations

import re
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

BASE = "http://127.0.0.1:8790"
OUT = Path(__file__).with_name("shots")
OUT.mkdir(exist_ok=True)
LOG = open(OUT / "log.txt", "w", encoding="utf-8")
n = 0


def shot(page: Page, name: str, full: bool = True) -> None:
    global n
    n += 1
    page.wait_for_load_state("networkidle")
    page.add_style_tag(content="nav.tabs{display:none !important}")  # the fixed menu floats mid-page in full shots
    page.wait_for_timeout(400)
    path = OUT / f"{n:02d}-{name}.png"
    page.screenshot(path=str(path), full_page=full)
    LOG.write(f"{path.name}  {page.url}\n")
    LOG.flush()


def form_dump(page: Page) -> str:
    return page.evaluate("""() => [...document.querySelectorAll('input,textarea,select')].map(i =>
      `${i.type} ${i.name}=${i.value} | ${(i.closest('fieldset')?.querySelector('legend')?.innerText||'').trim().slice(0,90)} | ${(i.closest('label')?.innerText||'').trim().slice(0,70)}`).join('\\n')""")


def submit(page: Page, form: str) -> None:
    page.click(f"{form} button.primary")
    page.wait_for_load_state()


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    ctx = browser.new_context(viewport={"width": 412, "height": 915}, device_scale_factor=2,
                              locale="en-IN")
    page = ctx.new_page()

    # 1. Welcome, both languages
    page.goto(BASE + "/?lang=en"); shot(page, "welcome-en")
    page.goto(BASE + "/?lang=hi"); shot(page, "welcome-hi")

    # 2. Sign up (invented owner; sample history ticked)
    page.goto(BASE + "/signup?lang=en")
    page.fill("input[name=name]", "Sunita")
    page.fill("input[name=business_name]", "Sunita Chai Stall")
    page.fill("input[name=email]", "sunita.c@example.com")
    page.fill("input[name=password]", "demo-pass-2027")
    page.check("input[name=language][value=en]")
    page.check("input[name=sample]")
    page.check("input[name=consent]")
    shot(page, "signup")
    submit(page, "form[action='/signup']")

    # 3. Placement test with business questions
    for name, value in [("s1", "2"), ("s2", "1"), ("s3", "1"), ("s4", "1"), ("biz_kind", "drinks"),
                        ("biz_dream", "shop"), ("q1", "0"), ("q2", "0"), ("q3", "1"), ("q4", "1"),
                        ("q5", "3"), ("q6", "0")]:
        page.check(f"input[name={name}][value='{value}']")
    page.fill("input[name=biz_product]", "Masala chai")
    page.select_option("select[name=biz_unit]", index=1)
    page.fill("input[name=biz_price]", "15")
    page.fill("input[name=biz_cost]", "7")
    page.fill("input[name=biz_weekly]", "350")
    page.fill("textarea[name=biz_vision]", "A small tea shop of my own near the bus stand")
    shot(page, "placement")
    submit(page, "form[action='/diagnostic']")
    shot(page, "level")

    # 4. Dashboard and course
    page.goto(BASE + "/"); shot(page, "dashboard")
    page.goto(BASE + "/learn"); shot(page, "course")
    modules = page.eval_on_selector_all("a[href^='/learn/']", "as => as.map(a => a.getAttribute('href'))")
    modules = [m for m in dict.fromkeys(modules) if re.fullmatch(r"/learn/[\w-]+", m)]
    LOG.write(f"modules {modules}\n")
    first = modules[0]
    page.goto(BASE + first); shot(page, "lesson")
    page.goto(BASE + first + "/test")
    LOG.write("TEST FORM\n" + form_dump(page) + "\n")
    shot(page, "test")
    # the result page lists (question, right answer, why) for each wrong answer; a question not
    # listed was answered right. Options come in a new order each time, so match by text.
    known: dict[str, str] = {}

    def learn(chosen: dict[str, str]) -> None:
        lines = [ln.strip() for ln in page.inner_text("main").split("\n") if ln.strip()]
        listed = {}
        if "The right answers" in lines:
            rest = lines[lines.index("The right answers") + 1:]
            for k in range(0, len(rest) - 2, 3):
                listed[rest[k]] = rest[k + 1]
        for qtext, label in chosen.items():
            known[qtext] = listed.get(qtext, label)

    def answer() -> dict[str, str]:
        chosen = {}
        for fs in page.query_selector_all("form fieldset"):
            qtext = re.sub(r"^\d+\.\s*", "", fs.query_selector("legend").inner_text().strip())
            opts = fs.query_selector_all("label")
            labels = [o.inner_text().strip() for o in opts]
            pick = labels.index(known[qtext]) if known.get(qtext) in labels else 0
            opts[pick].query_selector("input").check()
            chosen[qtext] = labels[pick]
        page.click("form button.primary"); page.wait_for_load_state()
        return chosen

    for attempt in range(5):
        page.goto(BASE + first + "/test")
        chosen = answer()
        if attempt == 0:
            shot(page, "test-result")
        learn(chosen)
        if "The right answers" not in page.inner_text("main"):
            break
    shot(page, "test-pass")

    # 5. Daily loop: today's card, enter a day, read-back, save, choose
    page.goto(BASE + "/today"); shot(page, "today")
    page.goto(BASE + "/entry")
    page.fill("textarea[name=text]", "tea bought 80 sold 74 left 6\nbun bought 20 sold 15 left 5\npuff bought 12 sold 12 left 0 soldout 18:30")
    shot(page, "entry")
    page.click("form[action='/entry'] button.primary"); page.wait_for_load_state()
    shot(page, "readback")
    page.click("button.primary"); page.wait_for_load_state()
    shot(page, "saved")
    page.goto(BASE + "/today")
    page.click("button[name=decision][value=accept]"); page.wait_for_load_state()
    shot(page, "accepted")

    # 6. Other pages
    for path, name in [("/days", "days"), ("/products", "products"), ("/library", "library"),
                       ("/simulator", "simulator"), ("/academy", "academy"), ("/academy/1", "academy-m1"),
                       ("/progress", "progress"), ("/calendar", "calendar"), ("/skills", "skills"),
                       ("/settings", "settings")]:
        page.goto(BASE + path); shot(page, name)
    for path, name in [("/academy/1/lesson/1", "academy-lesson"), ("/academy/1/simulation", "academy-sim"),
                       ("/academy/1/cases", "academy-cases")]:
        page.goto(BASE + path); shot(page, name)

    # 7. Hindi
    page.goto(BASE + "/settings")
    page.click("button[name=language][value=hi]"); page.wait_for_load_state()
    page.goto(BASE + "/"); shot(page, "dashboard-hi")
    page.goto(BASE + first); shot(page, "lesson-hi")
    page.goto(BASE + "/today"); shot(page, "today-hi")

    ctx.storage_state(path=str(OUT.parent / "state.json"))
    browser.close()
LOG.close()
