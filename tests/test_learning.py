from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import learning
from app.config import Settings
from app.main import create_app
from app.records import SkillEvidence, make_engine

ALL_RIGHT = {q["id"]: str(q["answer"]) for q in learning.diagnostic()["questions"]}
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
    assert [lv["written"] for lv in c["levels"]] == [True, False, False]
    assert [len(lv["modules"]) for lv in c["levels"]] == [3, 3, 3]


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
    assert "Six short questions" in page and "no pass or fail" in page
    r = client.post("/diagnostic", data={"q1": "0"})
    assert r.status_code == 422 and "5 still need an answer" in r.text
    r = client.post("/diagnostic", data={**ALL_RIGHT, "q3": wrong("q3")}, follow_redirects=False)
    assert r.headers["location"] == "/learn?tested=1"
    learn = client.get("/learn?tested=1").text
    assert "Recommended for you: Level 1" in learn
    assert "Focus on: deciding how many to make." in learn
    assert "you showed this skill; you can skip it" in learn
    assert "/learn/l1-stock" in learn  # the start button points at the weak skill's lesson


def test_all_skills_shown_recommends_level_2_with_level_1_open(client):
    client.post("/diagnostic", data=ALL_RIGHT)
    learn = client.get("/learn").text
    assert "Recommended for you: Level 2" in learn and "Level 2 is being written" in learn
    assert client.get("/learn/l1-margin", follow_redirects=False).status_code == 200


def test_locked_lesson_opens_after_the_one_before(client):
    wrong_all = {qid: wrong(qid) for qid in ALL_RIGHT}
    client.post("/diagnostic", data=wrong_all)
    assert client.get("/learn/l1-stock", follow_redirects=False).status_code == 303
    page = client.get("/learn/l1-margin").text
    assert "What each item earns" in page and "Read aloud" in page and "awaiting review" in page
    r = client.post("/learn/l1-margin/read", follow_redirects=False)
    assert r.headers["location"] == "/learn/l1-margin/test"
    assert client.get("/learn/l1-stock", follow_redirects=False).status_code == 303  # read is not enough
    assert "read</span>" in client.get("/learn").text


def test_unwritten_or_unknown_lessons_redirect(client):
    client.post("/diagnostic", data=ALL_RIGHT)
    assert client.get("/learn/l2-busy-days", follow_redirects=False).status_code == 303
    assert client.get("/learn/nope", follow_redirects=False).status_code == 303


def test_hindi_choice_falls_back_to_english_with_a_note(client):
    client.post("/diagnostic", data=ALL_RIGHT)
    client.post("/language", data={"language": "hi"})
    page = client.get("/learn/l1-margin").text
    assert "Hindi version of this lesson is not written yet" in page
    assert 'data-lang="en-IN"' in page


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


def test_a_shown_skill_is_never_locked(client):
    """Margin and records shown, stock not: records comes after stock but stays open."""
    client.post("/diagnostic", data={**ALL_RIGHT, "q3": wrong("q3")})
    learn = client.get("/learn").text
    assert "after the lesson before" not in learn
    assert client.get("/learn/l1-records", follow_redirects=False).status_code == 200
