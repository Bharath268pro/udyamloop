"""Dashboard, study days, streaks, daily challenge, calendar, library and certificates."""

import json
import re
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import i18n, journey, learning, personalize
from app.config import Settings
from app.main import create_app
from app.records import BusinessProfile, ChallengeAnswer, ModuleProgress, Owner, StudyDay, make_engine

TODAY = date(2026, 12, 23)  # a Wednesday
# Test values only.
SIGNUP = {"name": "Asha <i>", "email": "asha@example.invalid", "password": "test-only-pass", "language": "en", "consent": "on"}
ANSWERS = {"s1": "0", "s2": "0", "s3": "0", "s4": "0", "q1": "1", "q2": "1", "q3": "0", "q4": "1", "q5": "0", "q6": "1",
           "biz_kind": "preserves", "biz_product": "Mango pickle", "biz_unit": "jar", "biz_price": "150", "biz_cost": "90",
           "biz_weekly": "20", "biz_dream": "shop"}


class Clock:
    day = TODAY


@pytest.fixture()
def client():
    engine, clock = make_engine("sqlite://"), Clock()
    c = TestClient(create_app(Settings(database_url="unused"), engine=engine, today=lambda: clock.day))
    c.engine, c.clock = engine, clock
    c.post("/signup", data=SIGNUP)
    return c


@pytest.fixture()
def learner(client):
    client.post("/diagnostic", data=ANSWERS)
    return client


def rows(c, model):
    with Session(c.engine) as s:
        return s.exec(select(model)).all()


def test_new_owner_is_sent_to_the_test_before_the_dashboard(client):
    assert client.get("/", follow_redirects=False).headers["location"] == "/diagnostic"


@pytest.mark.parametrize("language", ["en", "hi"])
@pytest.mark.parametrize("path", ["/", "/learn", "/library", "/calendar", "/progress", "/settings", "/simulator", "/level", "/today",
                                  "/products", "/skills", "/business", "/learn/l1-idea", "/learn/l1-idea/test"])
def test_every_page_loads_with_navigation_and_escaped_name(learner, path, language):
    learner.post("/language", data={"language": language})
    r = learner.get(path)
    assert r.status_code == 200 and i18n.TEXT[language]["nav_library"] in r.text
    assert "Asha &lt;i&gt;" in r.text and "Asha <i>" not in r.text


def test_new_learner_starts_from_zero(learner):
    page = learner.get("/").text
    assert "0 min" in page and "0-day streak" in page and "0 of 6 modules done" in page and "Mango pickle" in page


def test_streak_counts_days_in_a_row():
    d = [TODAY - timedelta(days=i) for i in range(6)]
    assert journey.streak(set(), TODAY) == 0
    assert journey.streak({d[0], d[1], d[2]}, TODAY) == 3
    assert journey.streak({d[1], d[2]}, TODAY) == 2  # today is not over yet
    assert journey.streak({d[2], d[3]}, TODAY) == 0
    assert journey.longest_streak({d[0], d[2], d[3], d[4]}) == 3


def test_minutes_are_counted_at_most_once_a_minute(learner):
    now = datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc)
    with Session(learner.engine) as s:
        owner = s.exec(select(Owner)).one().id
        assert journey.add_minute(s, owner, TODAY, now)
        assert not journey.add_minute(s, owner, TODAY, now + timedelta(seconds=20))
        assert journey.add_minute(s, owner, TODAY, now + timedelta(seconds=60))
    assert rows(learner, StudyDay)[0].minutes == 2
    assert "2 min" in learner.get("/progress").text


def test_minute_endpoint_needs_sign_in(client):
    assert client.post("/study/minute").status_code == 204
    client.post("/logout")
    assert client.post("/study/minute", follow_redirects=False).headers["location"] == "/login"


def test_opening_a_lesson_starts_a_streak(learner):
    learner.get("/learn/l1-idea")
    assert "1-day streak" in learner.get("/").text


def test_challenge_keeps_the_first_answer_and_shows_feedback(learner):
    page = learner.get("/").text
    assert "Submit my answer" in page and "challenge is waiting" in page
    learner.post("/challenge", data={"choice": "0"})
    learner.post("/challenge", data={"choice": "1"})
    assert [a.choice for a in rows(learner, ChallengeAnswer)] == [0]
    page = learner.get("/").text
    assert "Your choice" in page and "Submit my answer" not in page and "all caught up" in page
    learner.clock.day += timedelta(days=1)
    assert "Submit my answer" in learner.get("/").text


@pytest.mark.parametrize("choice", ["", "9", "-1", "x", "²"])
def test_unknown_challenge_choice_is_ignored(learner, choice):
    assert learner.post("/challenge", data={"choice": choice}).status_code == 200
    assert rows(learner, ChallengeAnswer) == []


@pytest.mark.parametrize("kind", sorted(personalize.sectors()["kinds"]))
def test_challenges_are_complete_for_every_business(kind):
    p = BusinessProfile(owner_id=1, kind=kind, product="X", unit="piece", dream="shop")
    for language in ("en", "hi"):
        values = personalize.slots(p, language)
        for c in journey.challenges():
            assert len(c["options"]) == 3 and any(o["good"] for o in c["options"])
            for pair in [c["q"], *(o[k] for o in c["options"] for k in ("t", "f"))]:
                assert len(pair) == 2 and learning.text_in(pair, language).format_map(values)
                assert set(re.findall(r"\{\w+\}", pair[0])) == set(re.findall(r"\{\w+\}", pair[1]))


def test_calendar_moves_between_months_and_survives_bad_input(learner):
    assert "January 2027" in learner.get("/calendar?month=2027-01").text
    for bad in ("x", "2026-13", "0001-01", "9999-12"):
        assert "December 2026" in learner.get(f"/calendar?month={bad}").text
    assert "/calendar?month=2026-11" in learner.get("/calendar").text


def test_library_search_and_sector_links(learner):
    assert "Five Steps for Setting a Price" in learner.get("/library?q=PRICE").text
    r = learner.get("/library", params={"q": "<b>zzz"})
    assert "Nothing found" in r.text and "<b>zzz" not in r.text
    assert "foscos.fssai.gov.in" in learner.get("/library").text
    learner.post("/business", data={**ANSWERS, "biz_kind": "handloom"})
    assert "foscos.fssai.gov.in" not in learner.get("/library").text


def test_certificate_only_after_every_module_is_passed(learner):
    assert learner.get("/certificate/1", follow_redirects=False).status_code == 303
    with Session(learner.engine) as s:
        owner = s.exec(select(Owner)).one().id
        for m in learning.course()["levels"][0]["modules"]:
            s.add(ModuleProgress(owner_id=owner, module_id=m["id"], status="passed"))
        s.commit()
    r = learner.get("/certificate/1")
    assert "Certificate of completion" in r.text and "Asha &lt;i&gt;" in r.text and "not a government" in r.text
    for n in (0, 2, 9):
        assert learner.get(f"/certificate/{n}", follow_redirects=False).status_code == 303
    assert "/certificate/1" in learner.get("/progress").text


def test_test_results_appear_on_the_progress_page(learner):
    assert "will appear here" in learner.get("/progress").text
    page = learner.get("/learn/l1-idea/test").text
    attempt = re.search(r"/test/(\d+)", page).group(1)
    learner.post(f"/learn/l1-idea/test/{attempt}", data={})
    assert "0 of 6 right" in learner.get("/progress").text


def test_library_and_challenge_files_have_known_icons():
    ui = (learning.COURSE_DIR.parent.parent / "app" / "templates" / "_ui.html").read_text(encoding="utf-8")
    names = {x["icon"] for f in ("library.json", "challenges.json")
             for x in json.loads((learning.COURSE_DIR / f).read_text(encoding="utf-8"))} | set(journey.MODULE_ICONS.values())
    assert all(f'"{n}":' in ui for n in names)


def test_long_parts_have_their_own_pages(learner):
    page = learner.get("/").text
    assert "Your business mentor" in page and "Weekly earnings" not in page and 'href="/simulator"' in page
    assert "Weekly earnings" in learner.get("/simulator").text
