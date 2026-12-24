from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import learning
from app.config import Settings
from app.main import create_app
from app.records import SkillEvidence, make_engine

STARTING = {"s1": "0", "s2": "0", "s3": "0", "s4": "0"}  # an idea, nothing sold yet
SELLING = {"s1": "2", "s2": "1", "s3": "1", "s4": "1"}
ESTABLISHED = {"s1": "3", "s2": "3", "s3": "2", "s4": "2"}
RIGHT = {q["id"]: str(q["answer"]) for q in learning.diagnostic()["questions"]}
BUSINESS = {"biz_kind": "preserves", "biz_product": "Mango pickle", "biz_unit": "jar", "biz_price": "150",
            "biz_cost": "90", "biz_weekly": "20", "biz_dream": "shop", "biz_vision": ""}
ALL_RIGHT = {**STARTING, **BUSINESS, **RIGHT}
SIGNUP = {"name": "Asha", "email": "asha@example.invalid", "password": "test-only-pass", "language": "en",
          "consent": "on", "sample": "on"}  # test values only


def wrong(qid):
    q = next(q for q in learning.diagnostic()["questions"] if q["id"] == qid)
    return str((q["answer"] + 1) % len(q["options"]))


@pytest.fixture()
def engine():
    return make_engine("sqlite://")


@pytest.fixture()
def client(engine):
    c = TestClient(create_app(Settings(database_url="unused"), engine=engine, today=lambda: date(2026, 12, 13)))
    c.post("/signup", data=SIGNUP)
    return c


def test_content_files_are_valid_and_marked_draft():
    d, c = learning.diagnostic(), learning.course()
    assert d["draft"] and c["draft"]
    assert len(d["questions"]) == 6
    assert [len(lv["modules"]) for lv in c["levels"]] == [6, 4, 4]


def test_scoring_is_per_skill():
    answers = {**ALL_RIGHT, "q3": wrong("q3"), "q5": wrong("q5"), "q6": wrong("q6")}
    results, missing = learning.score(answers)
    assert missing == []
    states = {r.skill: (r.correct, r.state) for r in results}
    assert states == {"margin": (2, "shown"), "stock": (1, "practising"), "records": (0, "not_yet_shown")}


def test_unanswered_and_bad_answers_are_missing():
    _, missing = learning.score({"q1": "0", "q2": "9", "q3": "x"})
    assert missing == ["q2", "q3", "q4", "q5", "q6"]


def test_sign_up_leads_to_the_test_then_the_course(client):
    assert client.get("/learn", follow_redirects=False).headers["location"] == "/diagnostic"
    page = client.get("/diagnostic").text
    assert "What do you dream of" in page and "no pass or fail" in page and "Where is your business today?" in page
    r = client.post("/diagnostic", data={"q1": "0"})
    assert r.status_code == 422 and "9 still need an answer" in r.text
    r = client.post("/diagnostic", data={**ALL_RIGHT, "q3": wrong("q3")}, follow_redirects=False)
    assert r.headers["location"] == "/level"
    learn = client.get("/learn").text
    assert "Level 1: From idea to business" in learn and "Mango pickle" in learn
    assert "you already showed this; you can skip it" in learn


@pytest.mark.parametrize("answers, level", [
    (STARTING, 1),
    ({**ESTABLISHED, "s1": "0"}, 1),  # nothing sold yet: always the first level
    ({**ESTABLISHED, "s1": "1"}, 1),
    (SELLING, 2),
    ({**SELLING, "s1": "3"}, 2),  # long-running but local
    ({**SELLING, "s4": "2"}, 2),  # ambition alone is not level 3
    ({**ESTABLISHED, "s3": "1"}, 3),
    ({**ESTABLISHED, "s1": "2"}, 2),
    (ESTABLISHED, 3),
])
def test_business_level_from_stage_answers(answers, level):
    assert learning.business_level(answers) == (level, [])


def test_unanswered_stage_questions_give_no_level():
    assert learning.business_level({"s1": "9", "s2": "0"}) == (None, ["s1", "s3", "s4"])


@pytest.mark.parametrize("business, right, course", [(1, 0, 1), (1, 6, 1), (2, 2, 1), (2, 3, 2), (3, 2, 2), (3, 6, 3)])
def test_course_is_one_lower_when_the_basics_are_weak(business, right, course):
    assert learning.course_level(business, right, 6) == course


def test_result_page_shows_business_level_and_recommended_course(client):
    assert client.get("/level", follow_redirects=False).headers["location"] == "/diagnostic"
    page = client.post("/diagnostic", data=ALL_RIGHT).text
    assert "Level 1: Beginner" in page and "Start my first module" in page
    page = client.post("/diagnostic", data={**ESTABLISHED, **BUSINESS, **{q: wrong(q) for q in RIGHT}}).text
    assert "Level 3: Advanced" in page and "You got 0 of 6" in page
    assert '<h2 id="pick">Level 2: Growing your business</h2>' in page and 'href="/learn/l2-customers"' in page
    client.post("/language", data={"language": "hi"})
    page = client.get("/level").text
    assert "स्तर 3: उन्नत" in page and "Level 3" not in page


def status_after(done, level, shown=()):
    skills = {s: SkillEvidence(owner_id=1, skill=s, state="shown", source="t") for s in shown}
    plan = learning.recommend(skills, done, level)
    return plan, {v.id: v.status for _, views in plan.levels for v in views}


def test_modules_open_one_after_another():
    plan, st = status_after({}, 1)
    assert plan.start_module == "l1-idea" and st["l1-product"] == st["l2-customers"] == "locked"
    plan, st = status_after({"l1-idea": "read"}, 1)
    assert st["l1-product"] == "locked"  # reading is not enough
    plan, st = status_after({"l1-idea": "passed"}, 1)
    assert plan.start_module == "l1-product" and st["l1-product"] == "open" and st["l1-margin"] == "locked"


def test_recommended_level_is_open_and_lower_levels_stay_available():
    plan, st = status_after({}, 2)
    assert plan.start_module == "l2-customers"
    assert st["l1-idea"] == st["l2-customers"] == "open" and st["l3-expand"] == "locked"


def test_next_level_opens_when_the_one_before_is_finished():
    level = learning.course()["levels"]
    done = {m["id"]: "passed" for m in level[0]["modules"]}
    plan, st = status_after(done, 1)
    assert plan.start_module == "l2-customers" and st["l2-customers"] == "open" and st["l3-expand"] == "locked"
    done = {m["id"]: "passed" for lv in level for m in lv["modules"]}
    assert status_after(done, 1)[0].start_module is None


def test_locked_and_unknown_modules_go_back_to_the_course(client):
    client.post("/diagnostic", data=ALL_RIGHT)
    for path in ("/learn/l2-customers", "/learn/l2-customers/test", "/learn/nope"):
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/learn"


def test_owner_can_correct_a_skill_and_it_is_kept_as_evidence(client, engine):
    client.post("/diagnostic", data=ALL_RIGHT)
    client.post("/skills", data={"skill": "stock", "state": "practising"})
    page = client.get("/skills").text
    assert "changed by the owner" in page
    with Session(engine) as s:
        rows = s.exec(select(SkillEvidence).where(SkillEvidence.skill == "stock")).all()
        assert [r.source for r in rows] == ["diagnostic", "owner"]
    client.post("/skills", data={"skill": "stock", "state": "genius"})  # ignored
    assert "changed by the owner" in client.get("/skills").text


def test_a_shown_skill_is_never_locked():
    _, st = status_after({}, 1, shown=("margin", "records"))
    assert st["l1-margin"] == st["l1-records"] == "open" and st["l1-product"] == "locked"
    assert st["l1-stock"] == "open"  # the module before it can be skipped
