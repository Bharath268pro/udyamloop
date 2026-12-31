"""Today's market and the library's outside resources. No test goes online."""

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app import journey, learning, market, personalize
from app.config import Settings, load_settings
from app.main import create_app
from app.records import make_engine

TODAY = date(2026, 12, 31)
NOW = datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc)
# Invented figures in the shape the two sources use.
PRICES = {"status": "success", "data": {"records": [
    {"cmdt_name": "Cotton", "as_on_price": "9000.00", "one_day_ago_price": "9100.00", "reported_date": "29-12-2026"},
    {"cmdt_name": "Mustard", "as_on_price": "8000.00", "one_day_ago_price": "7000.00", "reported_date": "29-12-2026"},
    {"cmdt_name": "Tomato", "as_on_price": "1200.00", "one_day_ago_price": None, "reported_date": "29-12-2026"},
    {"cmdt_name": "Groundnut", "as_on_price": None, "one_day_ago_price": "7000.00", "reported_date": "29-12-2026"},
    {"cmdt_name": "Something new", "as_on_price": "5", "one_day_ago_price": "4", "reported_date": "29-12-2026"}]}}
DOLLAR = {"rates": {"2026-12-23": {"INR": 90.0}, "2026-12-30": {"INR": 91.8}}}
SIGNUP = {"name": "Asha", "email": "asha@example.invalid", "password": "test-only-pass", "language": "en", "consent": "on"}
ANSWERS = {"s1": "0", "s2": "0", "s3": "0", "s4": "0", "q1": "1", "q2": "1", "q3": "0", "q4": "1", "q5": "0", "q6": "1",
           "biz_kind": "preserves", "biz_product": "Mango pickle", "biz_unit": "jar", "biz_price": "150", "biz_cost": "90",
           "biz_weekly": "20", "biz_dream": "shop"}


class Source:
    def __init__(self, fail=()):
        self.urls, self.fail = [], fail

    def __call__(self, url):
        self.urls.append(url)
        name = "prices" if "agmarknet" in url else "dollar"
        if name in self.fail:
            raise OSError("offline")
        return PRICES if name == "prices" else DOLLAR


@pytest.fixture()
def session():
    with Session(make_engine("sqlite://")) as s:
        yield s


def learner(source=None, **answers):
    c = TestClient(create_app(Settings(database_url="unused"), engine=make_engine("sqlite://"), today=lambda: TODAY,
                              fetch_market=source))
    c.post("/signup", data=SIGNUP)
    c.post("/diagnostic", data={**ANSWERS, **answers})
    return c


# ---- reading and saving -------------------------------------------------------------------

def test_figures_are_read_with_their_real_date():
    got = market.read_prices(PRICES)
    assert got["day"] == "2026-12-29" and set(got["prices"]) == {"Cotton", "Mustard", "Tomato"}
    assert market.read_dollar(DOLLAR) == {"day": "2026-12-30", "now": "91.8", "before": "90.0", "since": "2026-12-23"}


@pytest.mark.parametrize("raw", ["", "abc", "NaN", "-5", "0", "1e99", None])
def test_impossible_prices_are_dropped(raw):
    assert market._amount(raw) is None


def test_sources_are_read_once_and_then_saved(session):
    source = Source()
    m = market.Market(source)
    assert m.latest(session, TODAY, NOW)["prices"]["day"] == "2026-12-29"
    m.latest(session, TODAY, NOW + timedelta(hours=1))
    assert len(source.urls) == 2
    assert market.Market(source).latest(session, TODAY, NOW + timedelta(hours=1)) and len(source.urls) == 2  # after a restart
    market.Market(source).latest(session, TODAY, NOW + timedelta(hours=7))
    assert len(source.urls) == 4


def test_an_outage_keeps_the_last_saved_figures_and_does_not_retry_at_once(session):
    market.Market(Source()).latest(session, TODAY, NOW)
    down = Source(fail=("prices", "dollar"))
    m, later = market.Market(down), NOW + timedelta(days=2)
    assert m.latest(session, TODAY, later)["prices"]["day"] == "2026-12-29"
    m.latest(session, TODAY, later)
    assert len(down.urls) == 2


@pytest.mark.parametrize("answer", [{}, {"data": []}, {"data": {"records": []}}, [], None])
def test_a_changed_format_is_treated_as_no_answer(session, answer):
    assert market.Market(lambda url: answer).latest(session, TODAY, NOW) == {}


def test_live_reading_is_off_unless_started_from_the_environment():
    assert not Settings().live_market and load_settings({}).live_market
    assert not load_settings({"UDYAMLOOP_LIVE_MARKET": "0"}).live_market


# ---- what an owner sees -----------------------------------------------------------------------

def test_view_shows_prices_a_kilo_and_the_biggest_move():
    v = market.view({"prices": market.read_prices(PRICES), "dollar": market.read_dollar(DOLLAR)}, "preserves", "food", "en")
    assert [(x.name, x.per_kg, x.change) for x in v["lines"]] == [
        ("Mustard seed", Decimal("80"), Decimal("14.3")), ("Tomato", Decimal("12"), None)]
    assert v["notable"].name == "Mustard seed" and v["dollar"]["change"] == Decimal("2.0")


def test_every_business_has_materials_with_names():
    for key, kind in personalize.sectors()["kinds"].items():
        names = market.FOR_KIND.get(key, market.FOR_SECTOR[kind["sector"]])
        assert names and all(n in market.MATERIALS for n in names)


def test_library_shows_the_market_for_her_materials():
    page = learner(Source()).get("/library").text
    assert "29 December" in page and "Mustard seed rose 14.3%" in page and "Mango pickle" in page and "₹91.80" in page
    assert "weaker" in page and "Cotton" not in page
    page = learner(Source(), biz_kind="handloom").get("/library").text
    assert "Cotton" in page and "Mustard" not in page and "No big moves" in page


def test_library_opens_and_says_so_when_there_are_no_figures():
    page = learner(Source(fail=("prices", "dollar"))).get("/library").text
    assert "could not be read" in page and "₹" not in page.split('id="market"')[1].split("</section>")[0]
    assert "Videos" in page


def test_nothing_about_the_owner_is_sent():
    source = Source()
    learner(source).get("/library")
    assert source.urls and not any(w in u.lower() for u in source.urls for w in ("asha", "mango", "example"))


# ---- outside resources --------------------------------------------------------------------------

def test_resources_are_complete_and_cover_every_module():
    items = json.loads((learning.COURSE_DIR / "resources.json").read_text(encoding="utf-8"))
    modules = {m["id"] for lv in learning.course()["levels"] for m in lv["modules"]}
    for r in items:
        assert r["type"] in {"video", "course", "book", "paper"} and r["lang"] in {"en", "hi"}
        assert r["url"].startswith("https://") and r["title"] and r["by"] and len(r["why"]) == 2 and all(r["why"])
        assert r["modules"] and set(r["modules"]) <= modules
    assert len({r["url"] for r in items}) == len({r["id"] for r in items}) == len(items)
    for sector in personalize.sectors()["sectors"]:
        for m in modules:
            assert journey.resources(sector, "en", module_id=m), (sector, m)


def test_library_has_outside_links_and_no_lesson_copies():
    c = learner()
    page = c.get("/library").text
    assert "openstax.org" in page and "nptel.ac.in" in page and "youtube.com" in page and "nber.org" in page
    assert "For your next module: From idea to first customers" in page and 'href="/learn/l1' not in page
    papers = c.get("/library?kind=paper").text
    assert "nber.org" in papers and "youtube.com" not in papers and 'id="market"' not in papers
    assert c.get("/library?kind=nonsense").status_code == 200


def test_hindi_resources_come_first_in_hindi():
    assert journey.resources("food", "hi")[0]["lang"] == "hi"


def test_lesson_links_to_its_own_resources():
    page = learner().get("/learn/l1-idea").text
    assert "Learn more about this" in page and "5-2-researching-potential-business-opportunities" in page
