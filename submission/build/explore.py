"""Explore the demo app: sign up a demo owner and print the diagnostic form's questions."""
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8790"

FORM_JS = """() => {
  const out = [];
  document.querySelectorAll('fieldset, .q, label').forEach(e => {});
  const groups = {};
  document.querySelectorAll('input, textarea, select').forEach(i => {
    const lab = (i.closest('label')?.innerText || document.querySelector(`label[for="${i.id}"]`)?.innerText || '').trim().replace(/\\s+/g,' ').slice(0,80);
    const fs = i.closest('fieldset')?.querySelector('legend')?.innerText?.trim().replace(/\\s+/g,' ').slice(0,100) || '';
    out.push(`${i.type} ${i.name}=${i.value} | ${fs} | ${lab}`);
  });
  return out.join('\\n');
}"""

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    ctx = b.new_context(viewport={"width": 412, "height": 900})
    page = ctx.new_page()
    page.goto(BASE + "/signup?lang=en")
    page.fill("input[name=name]", "Sunita")
    page.fill("input[name=business_name]", "Sunita Chai Stall")
    page.fill("input[name=email]", "sunita.demo@example.com")
    page.fill("input[name=password]", "demo-pass-2027")
    page.check("input[name=language][value=en]")
    page.check("input[name=sample]")
    page.check("input[name=consent]")
    page.click("form[action='/signup'] button.primary")
    page.wait_for_load_state()
    print("URL", page.url)
    print(page.evaluate(FORM_JS))
    ctx.storage_state(path="state.json")
    b.close()
