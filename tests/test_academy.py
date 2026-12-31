"""The Academy: programme plan, Module 1 content, the simulation engine and its pages."""

import json
import re
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import academy, simlab
from app.config import Settings
from app.main import create_app
from app.records import AcademyRun, make_engine

SIGNUP = {"name": "Asha", "email": "asha@example.invalid", "password": "test-only-pass", "language": "en", "consent": "on"}
READY = [m["n"] for m in academy.programme()["modules"] if academy.module(m["n"])]


@pytest.fixture()
def client():
    engine = make_engine("sqlite://")
    c = TestClient(create_app(Settings(database_url="unused"), engine=engine, today=lambda: date(2026, 12, 31)))
    c.engine = engine
    c.post("/signup", data=SIGNUP)
    return c


# ---- the plan ------------------------------------------------------------------------------

def test_programme_has_the_agreed_shape():
    p = academy.programme()
    assert [m["n"] for m in p["modules"]] == list(range(1, 16))
    assert [m["level"] for m in p["modules"]] == [1] * 5 + [2] * 5 + [3] * 5
    assert len(p["outcomes"]) == 15 and len(p["schedule"]) == p["weeks"] == 18
    assert {x for m in p["modules"] for x in m["plo"]} == set(range(1, 16))
    assert all(1 <= n <= 15 for c in p["competencies"] for n in c[4])


@pytest.mark.parametrize("n", READY)
def test_open_modules_are_complete(n):
    m, a = academy.module(n), academy.module(n)["assessment"]
    assert 8 <= len(m["outcomes"]) <= 12 and 5 <= len(m["lessons"]) <= 10
    codes = {o[0] for o in m["outcomes"]}
    for lesson in m["lessons"]:
        assert 3 <= len(lesson["check"]) <= 5 and 5 <= len(lesson["summary"]) <= 10 and set(lesson["outcomes"]) <= codes
        for key in ("definition", "text", "concepts", "terms", "framework", "steps", "application", "example", "mistakes", "practices"):
            assert lesson[key], (lesson["n"], key)
    assert [len(a[k]) for k in ("mcq", "short", "application", "scenario")] == [15, 5, 3, 2]
    assert all(len(set(q["o"])) == 4 and q["why"] for q in a["mcq"])
    assert {q["lo"] for k in a for q in a[k]} == codes  # every outcome is assessed
    assert len(m["cases"]) >= 2 and all(c["sources"] for c in m["cases"] if c["real"]) and all(len(c["parts"]) >= 9 for c in m["cases"])
    assert len(m["exercises"]) >= 3 and len(m["assignments"]) >= 2 and m["deliverable"]["fields"] and m["deliverable"]["rubric"]


def test_module_1_calculations():
    """Worked again here, independently of the text."""
    right = [q["o"][0] for q in academy.module(1)["assessment"]["mcq"]]
    assert right[4] == str((18 - 4) // 2) and right[8] == f"₹{25000 - 14000 - 4000:,}" and right[9] == f"₹{40 * (30 - 18) // 16}"
    assert 4 * 3 + 4 * 5 + 2 * 4 == 40 and 4 * 5 + 4 * 3 + 2 * 3 == 38 and right[11] == "A has 40 and B has 38"
    assert 20000 - 11500 - 3500 == 5000 and 30 * (60 - 38) / 12 == 55 and (15 - 3) / 0.75 == 16


# ---- the engine -----------------------------------------------------------------------------------

BASE = {"cash": 1000, "week": 0, "wanted": 0, "sold": 0, "revenue": 0, "profit": 0, "demand": 20, "price": 50, "unit_cost": 30,
        "hours_unit": 0.5, "hours": 20, "fixed": 40, "repay": 0, "home": 100, "satisfaction": 60, "skill_make": 3, "lowest_cash": 1000}


def test_a_week_follows_the_formulas():
    s = dict(BASE)
    w = simlab.trade_week(s)
    assert (w["wanted"], w["sold"], w["revenue"], w["profit"]) == (20, 20, 1000, 360)
    assert s["cash"] == 1000 + 360 - 100 and s["satisfaction"] == 60


@pytest.mark.parametrize("change, sold", [({"hours": 5}, 10), ({"cash": 90}, 3), ({"satisfaction": 0}, 8), ({"cash": -50}, 0), ({"demand": 0}, 0)])
def test_sales_are_limited_by_hours_money_and_customers(change, sold):
    s = {**BASE, **change}
    assert simlab.trade_week(s)["sold"] == sold


def play(sc, difficulty, seed, pick):
    run = simlab.start(sc, difficulty, seed)
    while (s := simlab.stage(sc, run)) is not None:
        run = simlab.decide(sc, run, s["id"], pick([o["id"] for o in s["options"] if simlab.available(run, o)]))
    return run


@pytest.mark.parametrize("n", READY)
def test_same_decisions_give_the_same_result(n):
    sc = simlab.scenario(n)
    for d in simlab.DIFFICULTIES:
        assert play(sc, d, 7, lambda o: o[0]) == play(sc, d, 7, lambda o: o[0])


@pytest.mark.parametrize("n", READY)
def test_every_beginner_path_ends_and_no_choice_always_wins(n):
    sc, open_runs, ends = simlab.scenario(n), [simlab.start(simlab.scenario(n), "beginner", 1)], []
    while open_runs:
        run = open_runs.pop()
        s = simlab.stage(sc, run)
        if s is None:
            ends.append(run)
            continue
        options = [o for o in s["options"] if simlab.available(run, o)]
        assert len(options) >= 2
        open_runs += [simlab.decide(sc, run, s["id"], o["id"]) for o in options]
    results = [(simlab.scores(sc, r), simlab.outcome(sc, r)) for r in ends]
    assert {o for _, o in results} == {"win", "partly", "stop"}
    assert all(0 <= v <= 100 for s, _ in results for v in s.values())
    richest = max(range(len(ends)), key=lambda i: ends[i]["state"]["profit"])
    assert results[richest][0]["overall"] < max(s["overall"] for s, _ in results)  # money alone is not the best result


@pytest.mark.parametrize("n", READY)
def test_scenarios_offer_real_choices_and_every_event_can_happen(n):
    sc = simlab.scenario(n)
    for s in sc["stages"]:
        for part in s.get("events", [s]):
            assert len(part["options"]) >= 3 and part["expert"]
            assert all(o[k] for o in part["options"] for k in ("cost", "operations", "customers", "risk", "short", "long", "result"))
        if "events" in s:
            seen = {simlab.stage(sc, {"stage": s["id"], "difficulty": "advanced", "seed": i})["event"] for i in range(60)}
            assert seen == {e["id"] for e in s["events"]}


def test_stale_unknown_and_unaffordable_choices_are_refused():
    sc = simlab.scenario(1)
    run = simlab.start(sc, "advanced", 1)
    for stage, option in (("choose", "lunch"), ("skills", "nope")):
        with pytest.raises(ValueError):
            simlab.decide(sc, run, stage, option)
    run["state"]["cash"] = 100
    with pytest.raises(ValueError):
        simlab.decide(sc, run, "skills", "course")


def test_running_out_of_money_offers_a_way_back_once():
    sc = simlab.scenario(1)
    run = simlab.start(sc, "beginner", 1)
    run["state"]["cash"] = 450
    run = simlab.decide(sc, run, "skills", "ask")
    assert run["stage"] == "recovery" and run["resume"] == "choose"
    run = simlab.decide(sc, run, "recovery", "advance")
    assert run["stage"] == "choose" and run["recovered"] and run["state"]["cash"] == 1350


# ---- the pages --------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/academy", "/academy/programme", "/academy/15", *(f"/academy/{n}{x}" for n in READY for x in (
    "", "/lesson/1", "/lesson/6", "/cases", "/practice", "/resources", "/test", "/written", "/portfolio", "/simulation"))])
def test_pages_open_and_need_sign_in(client, path):
    r = client.get(path)
    assert r.status_code == 200 and "Academy" in r.text
    client.post("/logout")
    assert client.get(path, follow_redirects=False).headers["location"] == "/login"


@pytest.mark.parametrize("path", ["/academy/0", "/academy/99", "/academy/2/test", "/academy/2/lesson/1", "/academy/1/lesson/9",
                                  "/academy/1/nope", "/academy/run/77"])
def test_unknown_places_go_back(client, path):
    assert client.get(path, follow_redirects=False).status_code == 303


def test_module_can_be_completed(client):
    for k in range(1, 7):
        client.post(f"/academy/1/lesson/{k}")
    client.post("/academy/1/written", data={"short0": "Risk is a chance."})
    assert "Model answer" in client.get("/academy/1/written").text
    page = client.post("/academy/1/portfolio", data={"savings": "20,000", "reserve": "₹11500", "payments": "3500", "strengths": "<b>x"}).text
    assert "Your affordable loss: ₹5,000" in page and "<b>x" not in page
    test = client.get("/academy/1/test").text
    seed = re.search(r'name="seed" value="(\w+)"', test).group(1)
    answers = {f"q{i}": str(q["answer"]) for i, q in enumerate(academy.questions(1, seed))}
    assert "0%" in client.post("/academy/1/test", data={"seed": seed}).text
    assert "100%." in client.post("/academy/1/test", data={"seed": seed, **answers}).text
    assert "80% done" in client.get("/academy/1").text
    finish(client, "beginner")
    assert "Module complete" in client.get("/academy/1").text


def finish(client, difficulty, pick=0):
    r = client.post("/academy/1/simulation", data={"difficulty": difficulty})
    url = r.url.path
    while 'name="stage"' in r.text:
        stage = re.search(r'name="stage" value="(\w+)"', r.text).group(1)
        options = re.findall(r'name="option" value="(\w+)" required\s*>', r.text)
        r = client.post(url, data={"stage": stage, "option": options[pick % len(options)], "reason": "Because <i>numbers</i>"})
    return r


def test_simulation_can_be_played_replayed_and_compared(client):
    r = finish(client, "beginner")
    assert "Your scores" in r.text and "Because &lt;i&gt;" in r.text
    r = finish(client, "advanced", pick=1)
    assert "Compare with your earlier plays" in r.text
    assert client.get("/academy/1/simulation").text.count("See play") == 2


def test_guidance_depends_on_difficulty(client):
    pages = {d: client.post("/academy/1/simulation", data={"difficulty": d}).text for d in simlab.DIFFICULTIES}
    assert "Guidance:" in pages["beginner"] and "Ask for a hint" in pages["intermediate"]
    assert "Guidance:" not in pages["advanced"] and "Ask for a hint" not in pages["advanced"]


def test_runs_are_private_and_old_pages_change_nothing(client):
    url = client.post("/academy/1/simulation", data={"difficulty": "beginner"}).url.path
    other = TestClient(client.app)
    other.post("/signup", data={**SIGNUP, "email": "ravi@example.invalid"})
    assert other.get(url, follow_redirects=False).headers["location"] == "/academy"
    other.post(url, data={"stage": "skills", "option": "ask"})
    client.post(url, data={"stage": "final", "option": "stop"})
    with Session(client.engine) as s:
        assert json.loads(s.exec(select(AcademyRun)).one().run_json)["history"] == []
