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


@pytest.fixture()
def client(engine):
    app = create_app(Settings(database_url="unused", seed_sample=True), engine=engine, today=lambda: TODAY)
    return TestClient(app)


def day_count(engine) -> int:
    with Session(engine) as s:
        return len(s.exec(select(DayEntry)).all())


def form(**kw):
    base = {"day": TODAY.isoformat(), "day_type": "normal", "text": GOOD}
    base.update(kw)
    return base


# ---- home and card ---------------------------------------------------------------

def test_home_shows_sample_label_and_bun_card(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "invented" in r.text
    assert "Bun: buy 13 tomorrow, not 20" in r.text
    assert "Yes, buy 13" in r.text
    assert "2026-12-14" in r.text  # tomorrow


def test_market_day_card_asks_for_more_days(client):
    r = client.get("/?day_type=market")
    assert "Keep recording your sales" in r.text
    assert "Yes, buy" not in r.text


def test_unknown_day_type_falls_back_to_normal(client):
    assert "Bun: buy 13" in client.get("/?day_type=xyz").text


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
    assert r.status_code == 303 and r.headers["location"] == "/?saved_day=2026-12-13"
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
    home = client.get("/")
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
    home = client.get("/")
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
    assert "you will buy 13" in client.get("/").text


def test_postpone_and_reject_store_no_quantity(engine):
    for decision, words in (("postpone", "not tomorrow"), ("reject", "you said no")):
        app = create_app(Settings(database_url="unused"), engine=make_engine("sqlite://"), today=lambda: TODAY)
        c = TestClient(app)
        c.post("/choice", data=choice(decision=decision))
        assert words in c.get("/").text


# ---- whole loop through the pages (stand-in reader) ---------------------------

def test_full_loop_through_pages(client, engine):
    """Enter a day, confirm it, answer the card. Stand-in reader only: tests wiring, not language ability."""
    assert "Is this right?" in client.post("/entry", data=form()).text
    assert client.post("/entry/confirm", data=form()).status_code == 200  # redirect followed to home
    home = client.get("/")
    assert "Bun: buy" in home.text
    client.post("/choice", data=choice())
    assert "Your plan for tomorrow" in client.get("/").text


# ---- settings -------------------------------------------------------------------

def test_settings_from_environment():
    s = load_settings({"DATABASE_URL": "sqlite:///x.db", "UDYAMLOOP_SEED_SAMPLE": "0"})
    assert s == Settings(database_url="sqlite:///x.db", seed_sample=False)
    assert load_settings({}) == Settings()
    with pytest.raises(ValueError):
        load_settings({"UDYAMLOOP_SEED_SAMPLE": "maybe"})


def test_empty_database_without_sample_refuses_clearly():
    app = create_app(Settings(database_url="unused", seed_sample=False), engine=make_engine("sqlite://"))
    with pytest.raises(RuntimeError, match="no business"):
        TestClient(app).get("/")
