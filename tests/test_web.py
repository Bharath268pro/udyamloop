import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.config import Settings, load_settings
from app.main import create_app
from app.records import Choice, DayEntry, Recommendation, make_engine

TODAY = date(2026, 12, 13)  # a Sunday after the invented diary's last day
GOOD = "bun bought 20 sold 14 left 6\ntea bought 50 sold 44 left 6"


@pytest.fixture()
def engine():
    return make_engine("sqlite://")


SIGNUP = {"name": "Test Owner", "email": "owner@example.invalid", "password": "test-only-pass",
          "language": "en", "sample": "on", "consent": "on"}


def signed_in(app, **kw) -> TestClient:
    """A browser that has created an account with the invented sample stall. Test values only."""
    c = TestClient(app)
    r = c.post("/signup", data={**SIGNUP, **kw}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return c


@pytest.fixture()
def client(engine):
    app = create_app(Settings(database_url="unused"), engine=engine, today=lambda: TODAY)
    return signed_in(app)


def day_count(engine) -> int:
    with Session(engine) as s:
        return len(s.exec(select(DayEntry)).all())


def form(**kw):
    base = {"day": TODAY.isoformat(), "day_type": "normal", "text": GOOD}
    base.update(kw)
    return base


# ---- home and card ---------------------------------------------------------------

def test_home_shows_sample_label_and_bun_card(client):
    r = client.get("/today")
    assert r.status_code == 200
    assert "invented" in r.text
    assert "Bun: buy 13 tomorrow, not 20" in r.text
    assert "Yes, buy 13" in r.text
    assert "2026-12-14" in r.text  # tomorrow


def test_market_day_card_asks_for_more_days(client):
    r = client.get("/today?day_type=market")
    assert "Keep recording your sales" in r.text
    assert "Yes, buy" not in r.text


def test_unknown_day_type_falls_back_to_normal(client):
    assert "Bun: buy 13" in client.get("/today?day_type=xyz").text


# ---- entering a day -----------------------------------------------------------

def test_entry_page_lists_items_and_reader(client):
    r = client.get("/entry")
    assert r.status_code == 200
    assert "bun, biscuit" not in r.text  # sorted list, checked below
    assert "biscuit, bun, puff, tea" in r.text
    assert "not generative AI" in r.text


def test_good_entry_reads_back_and_saves_nothing(client, engine):
    r = client.post("/entry", data=form())
    assert r.status_code == 200
    assert "Is this right?" in r.text
    assert "Bun: bought 20, sold 14, left 6" in r.text
    assert "(normal day)" in r.text
    assert day_count(engine) == 12


def test_missing_count_asks_a_question(client):
    r = client.post("/entry", data=form(text="bun bought 20 sold 14"))
    assert r.status_code == 422
    assert "how many left?" in r.text


def test_future_date_is_refused(client):
    r = client.post("/entry", data=form(day="2026-12-20"))
    assert r.status_code == 422
    assert "future" in r.text


def test_bad_date_is_refused(client):
    r = client.post("/entry", data=form(day="not-a-date"))
    assert r.status_code == 422


def test_edit_returns_form_with_text_kept(client):
    r = client.post("/entry", data=form(action="edit"))
    assert r.status_code == 200
    assert "bun bought 20 sold 14 left 6" in r.text
    assert "Is this right?" not in r.text


def test_confirm_saves_and_returns_home(client, engine):
    r = client.post("/entry/confirm", data=form(), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/today?saved_day=2026-12-13&word=saved"
    assert day_count(engine) == 13
    home = client.get(r.headers["location"])
    assert "Saved 2026-12-13." in home.text
    assert "13 days saved" in home.text


def test_confirm_twice_is_refused(client, engine):
    client.post("/entry/confirm", data=form())
    r = client.post("/entry/confirm", data=form())
    assert r.status_code == 409
    assert "already saved" in r.text
    assert day_count(engine) == 13


def test_confirm_rechecks_the_text(client, engine):
    """A changed or tampered form cannot save impossible counts."""
    r = client.post("/entry/confirm", data=form(text="bun bought 20 sold 25 left 0"))
    assert r.status_code == 422
    assert day_count(engine) == 12


def test_typed_text_is_escaped(client):
    r = client.post("/entry", data=form(text="<script>alert(1)</script> bought 1 sold 1 left 0"))
    assert "<script>alert(1)</script>" not in r.text
    assert "&lt;script&gt;" in r.text


# ---- answering the card -----------------------------------------------------

def choice(**kw):
    base = {"day_type": "normal", "item": "bun", "kind": "buy_less", "decision": "accept"}
    base.update(kw)
    return base


def test_accept_is_stored_with_the_card_shown(client, engine):
    r = client.post("/choice", data=choice(), follow_redirects=False)
    assert r.status_code == 303
    home = client.get("/today")
    assert "Your plan for tomorrow" in home.text
    assert "you will buy 13" in home.text
    with Session(engine) as s:
        rec = s.exec(select(Recommendation)).one()
        ch = s.exec(select(Choice)).one()
    assert rec.for_day == date(2026, 12, 14) and rec.item == "bun" and rec.template == "template-v1"
    assert rec.card_text.startswith("Bun: buy 13 tomorrow, not 20")
    assert json.loads(rec.figures_json)["avg_leftover_cost"] == "₹31"
    assert (ch.decision, ch.chosen_qty) == ("accept", 13)


def test_change_needs_a_number(client, engine):
    r = client.post("/choice", data=choice(decision="change", chosen_qty="lots"), follow_redirects=False)
    assert r.headers["location"].endswith("error=number")
    assert "Please type a whole number" in client.get(r.headers["location"]).text
    client.post("/choice", data=choice(decision="change", chosen_qty="15", reason="wedding nearby"))
    home = client.get("/today")
    assert "you will buy 15" in home.text and "wedding nearby" in home.text


def test_stale_card_is_refused(client, engine):
    r = client.post("/choice", data=choice(item="puff", kind="try_more"), follow_redirects=False)
    assert r.headers["location"].endswith("error=changed")
    with Session(engine) as s:
        assert s.exec(select(Recommendation)).all() == []


def test_unknown_decision_is_refused(client):
    r = client.post("/choice", data=choice(decision="maybe"), follow_redirects=False)
    assert r.headers["location"].endswith("error=decision")


def test_second_answer_for_same_day_is_refused(client):
    client.post("/choice", data=choice())
    r = client.post("/choice", data=choice(decision="reject"), follow_redirects=False)
    assert r.headers["location"].endswith("error=changed") or r.headers["location"].endswith("error=already")
    assert "you will buy 13" in client.get("/today").text


def test_postpone_and_reject_store_no_quantity(engine):
    for decision, words in (("postpone", "not tomorrow"), ("reject", "you said no")):
        app = create_app(Settings(database_url="unused"), engine=make_engine("sqlite://"), today=lambda: TODAY)
        c = signed_in(app)
        c.post("/choice", data=choice(decision=decision))
        assert words in c.get("/today").text


# ---- whole loop through the pages (stand-in reader) ---------------------------

def test_full_loop_through_pages(client, engine):
    """Enter a day, confirm it, answer the card. Stand-in reader only: tests wiring, not language ability."""
    assert "Is this right?" in client.post("/entry", data=form()).text
    assert client.post("/entry/confirm", data=form()).status_code == 200  # redirect followed to home
    home = client.get("/today")
    assert "Bun: buy" in home.text
    client.post("/choice", data=choice())
    assert "Your plan for tomorrow" in client.get("/today").text


# ---- settings -------------------------------------------------------------------

def test_settings_from_environment():
    s = load_settings({"DATABASE_URL": "sqlite:///x.db", "UDYAMLOOP_SECURE_COOKIES": "1"})
    assert s == Settings(database_url="sqlite:///x.db", secure_cookies=True, live_market=True)
    assert load_settings({}) == Settings(live_market=True)
    with pytest.raises(ValueError):
        load_settings({"UDYAMLOOP_SECURE_COOKIES": "maybe"})


# ---- Sprint 1: correcting a saved day -----------------------------------------

LAST = "2026-12-12"  # last day of the invented diary, a market day


def test_saved_days_page_lists_newest_first(client):
    r = client.get("/days")
    assert r.status_code == 200
    assert r.text.index("2026-12-12") < r.text.index("2026-11-30")


def test_edit_page_prefills_the_saved_figures(client):
    r = client.get(f"/days/{LAST}/edit")
    assert r.status_code == 200
    assert "Correct 2026-12-12" in r.text
    assert "bun bought 20 sold 20 left 0 soldout 18:30" in r.text
    assert "biscuit bought 0 sold 7 left" in r.text and "opening" in r.text
    assert 'value="market" checked' in r.text


def test_edit_unknown_day_is_refused(client):
    assert client.get("/days/2026-12-25/edit").status_code == 404
    assert client.get("/days/not-a-day/edit").status_code == 404


def test_new_entry_for_saved_day_points_to_correction(client):
    r = client.post("/entry", data=form(day=LAST))
    assert r.status_code == 409 and f"/days/{LAST}/edit" in r.text


def correct_form(text, **kw):
    base = {"day": LAST, "day_type": "market", "text": text, "mode": "correct"}
    base.update(kw)
    return base


def current_market_text(client):
    import html, re
    page = client.get(f"/days/{LAST}/edit").text
    return html.unescape(re.search(r'<textarea[^>]*>(.*?)</textarea>', page, re.S).group(1))


def test_correction_replaces_the_day_and_keeps_the_old_figures(client, engine):
    from app.records import Correction, entry_for_day, lines_for_entry

    text = current_market_text(client).replace("tea bought 70 sold 68 left 2", "tea bought 70 sold 65 left 5")
    r = client.post("/entry", data=correct_form(text))
    assert r.status_code == 200 and "Yes, save the correction" in r.text
    r = client.post("/entry/confirm", data=correct_form(text), follow_redirects=False)
    assert r.headers["location"] == f"/today?saved_day={LAST}&word=corrected"
    assert "Corrected 2026-12-12." in client.get(r.headers["location"]).text
    with Session(engine) as s:
        entry = entry_for_day(s, 1, date(2026, 12, 12))
        tea = {it.name: ln for ln, it in lines_for_entry(s, entry.id)}["tea"]
        assert (tea.sold, tea.left) == (65, 5)
        (corr,) = s.exec(select(Correction)).all()
        assert '"sold": 68' in corr.old_lines_json and corr.old_day_type == "market"
    assert day_count(engine) == 12


def test_correction_of_unsaved_day_is_refused(client):
    r = client.post("/entry/confirm", data=correct_form(GOOD, day="2026-12-13", day_type="normal"))
    assert r.status_code == 404 and "nothing to correct" in r.text


def test_correction_still_checks_the_arithmetic(client, engine):
    r = client.post("/entry/confirm", data=correct_form("bun bought 20 sold 25 left 0"))
    assert r.status_code == 422


def test_correction_that_breaks_next_days_opening_is_refused(client):
    """Biscuits keep: changing 2 Dec's closing count would contradict 3 Dec's opening count."""
    page = client.get("/days/2026-12-02/edit").text
    import html, re
    text = html.unescape(re.search(r'<textarea[^>]*>(.*?)</textarea>', page, re.S).group(1))
    import re as _re
    m = _re.search(r"biscuit bought (\d+) sold (\d+) left (\d+) opening (\d+)", text)
    bought, sold, left, opening = map(int, m.groups())
    changed = text.replace(m.group(0), f"biscuit bought {bought} sold {sold - 1} left {left + 1} opening {opening}")
    r = client.post("/entry/confirm", data={"day": "2026-12-02", "day_type": "normal", "text": changed, "mode": "correct"})
    assert r.status_code == 422 and "must end with" in r.text


# ---- Sprint 1: outcome on the home page ---------------------------------------

def test_outcome_appears_after_an_accepted_plan_and_a_new_day(engine):
    days = iter([date(2026, 12, 13), date(2026, 12, 14), date(2026, 12, 15)])
    current = {"d": next(days)}
    app = create_app(Settings(database_url="unused"), engine=engine, today=lambda: current["d"])
    c = signed_in(app)
    c.post("/choice", data={"day_type": "normal", "item": "bun", "kind": "buy_less", "decision": "accept"})
    current["d"] = next(days)  # 14 Dec: the plan starts today
    home = c.get("/today").text
    assert "Bun: your plan of 13 a day started 14 Dec" in home
    c.post("/entry/confirm", data={"day": "2026-12-14", "day_type": "normal",
                                   "text": "bun bought 13 sold 13 left 0\ntea bought 50 sold 45 left 5"})
    home = c.get("/today").text
    assert "Bun since 14 Dec: you planned 13 a day" in home
    assert "You bought 13 on 1 of 1 normal day." in home
    assert "Too early to judge" in home


def test_no_outcome_without_an_accepted_plan(client):
    assert "you planned" not in client.get("/today").text


# ---- Sprint 1: products --------------------------------------------------------

def product(**kw):
    base = {"name": "samosa", "label_en": "Samosa", "label_hi": "समोसा", "price": "15", "cost": "9"}
    base.update(kw)
    return base


def test_products_page_lists_items_with_margins(client):
    r = client.get("/products")
    assert "Bun" in r.text and "Sells at ₹8, costs ₹5" in r.text and "Keeps ₹3 on each one." in r.text
    assert "(your estimate)" in r.text  # tea


def test_add_product_then_enter_it(client, engine):
    r = client.post("/products/save", data=product(), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/products?saved=samosa"
    assert "Sells at ₹15, costs ₹9" in client.get("/products").text
    r = client.post("/entry", data=form(text="samosa bought 30 sold 28 left 2"))
    assert "Samosa: bought 30, sold 28, left 2" in r.text


@pytest.mark.parametrize(
    "fields, words",
    [
        ({"name": "Samosa Big"}, "one word in small letters"),
        ({"name": "bun"}, "already an item called bun"),
        ({"price": "abc"}, "Price: type a number"),
        ({"cost": "-1"}, "Cost: must be between"),
        ({"price": "8.555"}, "two digits"),
        ({"keeps": "on", "made_as_needed": "on"}, "Untick one"),
    ],
)
def test_bad_product_forms_are_explained(client, fields, words):
    r = client.post("/products/save", data=product(**fields))
    assert r.status_code == 422 and words in r.text


def test_edit_price_keeps_saved_days_unchanged(client, engine):
    from app.records import Item, day_records
    from app.calc import day_summary

    with Session(engine) as s:
        bun = s.exec(select(Item).where(Item.name == "bun")).one()
        before = [day_summary(r.lines).revenue for r in day_records(s, 1)]
    r = client.get(f"/products/{bun.id}")
    assert 'value="8"' in r.text and 'value="5"' in r.text
    client.post("/products/save", data=product(item_id=str(bun.id), name="bun", label_en="Bun", price="10", cost="5"))
    with Session(engine) as s:
        assert [day_summary(r.lines).revenue for r in day_records(s, 1)] == before
    assert "Sells at ₹10, costs ₹5" in client.get("/products").text


def test_retired_item_cannot_be_entered_and_can_be_restored(client, engine):
    from app.records import Item

    with Session(engine) as s:
        puff = s.exec(select(Item).where(Item.name == "puff")).one()
    client.post(f"/products/{puff.id}/active", data={"active": "0"})
    assert "Restore puff" in client.get("/products").text
    r = client.post("/entry", data=form(text="puff bought 5 sold 5 left 0"))
    assert r.status_code == 422 and "puff is retired" in r.text
    assert "puff" not in client.get("/entry").text.split("Items:")[1].split(".")[0]
    client.post(f"/products/{puff.id}/active", data={"active": "1"})
    assert client.post("/entry", data=form(text="puff bought 5 sold 5 left 0")).status_code == 200


def test_retired_item_gets_no_card(client, engine):
    from app.records import Item

    with Session(engine) as s:
        bun = s.exec(select(Item).where(Item.name == "bun")).one()
    client.post(f"/products/{bun.id}/active", data={"active": "0"})
    home = client.get("/today").text
    assert "Bun: buy" not in home and "Puff: try 6" in home


def test_unknown_product_redirects(client):
    assert client.get("/products/999", follow_redirects=False).status_code == 303
