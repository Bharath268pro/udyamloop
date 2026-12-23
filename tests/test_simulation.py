import json
import re
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import simulation
from app.cards import numbers_in
from app.config import Settings
from app.main import create_app
from app.records import GeneratedText, SkillEvidence, TestAttempt, make_engine
from app.sample import load_diary
from app.writer import ClaudeWriter, TemplateWriter, check_numbers, personalized_example

LABELS = {"bun": "Bun", "puff": "Puff", "tea": "Tea", "biscuit": "Biscuit packet"}
SIGNUP = {"name": "Asha", "email": "asha@example.invalid", "password": "test-only-pass", "language": "en",
          "consent": "on"}  # test values only


@pytest.fixture(scope="module")
def facts():
    return simulation.stall_facts(load_diary().day_records(), LABELS)


def test_facts_come_from_the_records(facts):
    assert not facts.from_sample
    names = [f.name for f in facts.items]
    assert names == ["bun", "puff"]  # bun earns most a day (14 × ₹3 > 5 × ₹8); tea and biscuits left out
    bun = next(f for f in facts.items if f.name == "bun")
    assert (bun.usual_sold, bun.low, bun.high, bun.usual_bought) == (14, 12, 15, 20)
    assert facts.day is not None and facts.day.item == "bun"


def test_no_records_falls_back_to_the_sample_and_says_so():
    f = simulation.stall_facts([], {})
    assert f.from_sample and f.items
    text, _ = simulation.example_facts("margin", f)
    assert text.startswith("At the sample stall")


@pytest.mark.parametrize("skill", ["margin", "stock", "records"])
def test_answers_are_computed_and_options_distinct(facts, skill):
    for seed in range(20):
        qs = simulation.build_test(skill, facts, seed)
        assert len(qs) == 4
        for q in qs:
            assert len(set(q.options)) == len(q.options) >= 2
            assert 0 <= q.answer < len(q.options)
            assert q.topic in simulation.TOPICS


def test_specific_answers_are_right(facts):
    qs = {q.topic: q for q in simulation.build_test("margin", facts, 1)}
    q = qs["unit_margin"]
    m = re.search(r"sells for ₹(\d+) and costs you ₹(\d+)", q.text)
    assert q.options[q.answer] == f"₹{int(m.group(1)) - int(m.group(2))}"
    s = {q.topic: q for q in simulation.build_test("stock", facts, 1)}
    q = s["leftover_vs_missed"]
    cost, margin = (Decimal(x) for x in re.findall(r"₹(\d+)", q.text))
    expected = "A leftover one" if cost > margin else "A missed sale" if margin > cost else "They cost the same"
    assert q.options[q.answer] == expected


def test_grading_and_weak_topics(facts):
    qs = simulation.to_json(simulation.build_test("stock", facts, 3))
    all_right = {f"q{i}": str(q["answer"]) for i, q in enumerate(qs)}
    assert simulation.grade(qs, all_right)[0] == 4
    one_wrong = {**all_right, "q1": str((qs[1]["answer"] + 1) % len(qs[1]["options"]))}
    right, weak, wrong = simulation.grade(qs, one_wrong)
    assert (right, weak, wrong) == (3, [qs[1]["topic"]], [1]) and simulation.passed(3, 4)
    right, weak, _ = simulation.grade(qs, {})
    assert right == 0 and len(weak) == 4 and not simulation.passed(0, 4)


@pytest.mark.parametrize("skill", ["margin", "stock", "records"])
def test_fixed_example_passes_its_own_number_check(facts, skill):
    text, allowed = simulation.example_facts(skill, facts)
    assert check_numbers(text, allowed) == [], (text, numbers_in(text))


# ---- the writer and the number checker -----------------------------------------------

class FakeBlock:
    def __init__(self, text):
        self.type, self.text = "text", text


class FakeResponse:
    def __init__(self, text, stop="end_turn"):
        self.content, self.stop_reason = [FakeBlock(text)], stop


class FakeClient:
    """Stands in for anthropic.Anthropic(); records each request. Not a real model."""

    def __init__(self, reply, stop="end_turn"):
        self.reply, self.stop, self.calls = reply, stop, []
        self.beta = self
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        if isinstance(self.reply, Exception):
            raise self.reply
        return FakeResponse(self.reply, self.stop)


@pytest.fixture()
def session():
    engine = make_engine("sqlite://")
    with Session(engine) as s:
        from app.records import Business, Owner
        b = Business(name="t")
        s.add(b)
        s.flush()
        s.add(Owner(business_id=b.id, name="t", email="t@example.invalid", password_hash="x"))
        s.commit()
        yield s


def write(session, client, facts, skill="stock", language="en"):
    fixed, allowed = simulation.example_facts(skill, facts)
    return personalized_example(
        session, ClaudeWriter(client=client, model="claude-opus-5-5"), owner_id=1, purpose=f"example:{skill}",
        facts=simulation.facts_summary(skill, facts), fixed=fixed, allowed=allowed, language=language), fixed


def test_good_model_text_is_shown_and_stored(session, facts):
    client = FakeClient("Your stall usually sells 14 Bun, most days 12 to 15. Each leftover loses ₹5, a missed sale ₹3.")
    written, _ = write(session, client, facts)
    assert written.source == "model" and "₹5" in written.text
    call = client.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["output_config"] == {"effort": "low"}
    assert call["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in call["betas"]
    row = session.exec(select(GeneratedText)).one()
    assert row.checker_ok and json.loads(row.settings_json)["effort"] == "low"


def test_invented_number_is_blocked_and_fixed_text_shown(session, facts):
    written, fixed = write(session, FakeClient("You will earn ₹999 more if you buy 3 fewer."), facts)
    assert written.source == "fixed" and written.text == fixed
    assert not session.exec(select(GeneratedText)).one().checker_ok


@pytest.mark.parametrize("client", [FakeClient(RuntimeError("no network")), FakeClient("x", stop="refusal")])
def test_model_failure_shows_fixed_text(session, facts, client):
    written, fixed = write(session, client, facts)
    assert written.text == fixed and written.source == "fixed"


def test_repeat_request_is_served_from_the_store(session, facts):
    client = FakeClient("Your stall usually sells 14 Bun.")
    write(session, client, facts)
    write(session, client, facts)
    assert len(client.calls) == 1


def test_language_reaches_the_prompt(session, facts):
    client = FakeClient("आपकी दुकान पर ₹12")
    write(session, client, facts, language="hi")
    assert "Write in Hindi" in client.calls[0]["system"]


def test_template_writer_never_calls_anything(session, facts):
    fixed, allowed = simulation.example_facts("margin", facts)
    w = personalized_example(session, TemplateWriter(), owner_id=1, purpose="x", facts={}, fixed=fixed,
                             allowed=allowed, language="en")
    assert w.text == fixed and session.exec(select(GeneratedText)).all() == []


# ---- the pages: lesson example, test, pass or revise -------------------------------

@pytest.fixture()
def client():
    engine = make_engine("sqlite://")
    app = create_app(Settings(database_url="unused"), engine=engine, today=lambda: date(2026, 12, 13),
                     writer=TemplateWriter())
    c = TestClient(app)
    c.post("/signup", data={**SIGNUP, "sample": "on"})
    wrong_all = {"q1": "1", "q2": "1", "q3": "0", "q4": "1", "q5": "0", "q6": "1"}
    c.post("/diagnostic", data=wrong_all)
    c.engine = engine
    return c


def take_test(client, module_id, right=True):
    page = client.get(f"/learn/{module_id}/test").text
    attempt = int(re.search(rf"/learn/{module_id}/test/(\d+)", page).group(1))
    with Session(client.engine) as s:
        qs = json.loads(s.get(TestAttempt, attempt).questions_json)
    answers = {f"q{i}": str(q["answer"] if right else (q["answer"] + 1) % len(q["options"])) for i, q in enumerate(qs)}
    return client.post(f"/learn/{module_id}/test/{attempt}", data=answers), attempt


def test_lesson_shows_an_example_from_the_owners_stall(client):
    page = client.get("/learn/l1-stock", follow_redirects=False)
    assert page.status_code == 303  # locked until margin is passed
    page = client.get("/learn/l1-margin").text
    assert "An example from your stall" in page and "At your stall: Bun sells for ₹8" in page


def test_test_uses_the_stalls_numbers(client):
    page = client.get("/learn/l1-margin/test").text
    assert "using your own stall's numbers" in page and "Get 3 right" in page and "Bun" in page


def test_failing_shows_weak_topics_and_keeps_next_locked(client):
    r, attempt = take_test(client, "l1-margin", right=False)
    assert "0 of 4 right" in r.text and "Brush up on these" in r.text and "What one item earns" in r.text
    assert "The right answers" in r.text
    assert client.get("/learn/l1-stock", follow_redirects=False).status_code == 303
    with Session(client.engine) as s:
        ev = s.exec(select(SkillEvidence).where(SkillEvidence.source == "module_test")).one()
        assert ev.state == "practising" and "0 of 4" in ev.detail


def test_passing_opens_the_next_lesson_and_updates_the_skill(client):
    r, _ = take_test(client, "l1-margin")
    assert "4 of 4 right" in r.text and "Passed" in r.text
    assert client.get("/learn/l1-stock", follow_redirects=False).status_code == 200
    assert "passed</span>" in client.get("/learn").text
    assert "4 of 4 right in the what each item earns test" in client.get("/skills").text


def test_an_attempt_is_graded_once(client):
    r, attempt = take_test(client, "l1-margin", right=False)
    with Session(client.engine) as s:
        qs = json.loads(s.get(TestAttempt, attempt).questions_json)
    again = client.post(f"/learn/l1-margin/test/{attempt}", data={f"q{i}": str(q["answer"]) for i, q in enumerate(qs)})
    assert "0 of 4 right" in again.text  # still the first result


def test_someone_elses_attempt_is_refused(client):
    _, attempt = take_test(client, "l1-margin", right=False)
    other = TestClient(client.app)
    other.post("/signup", data={**SIGNUP, "email": "ravi@example.invalid", "sample": "on"})
    other.post("/diagnostic", data={"q1": "1", "q2": "1", "q3": "0", "q4": "1", "q5": "0", "q6": "1"})
    r = other.post(f"/learn/l1-margin/test/{attempt}", data={}, follow_redirects=False)
    assert r.status_code == 303


def test_locked_module_test_redirects(client):
    assert client.get("/learn/l1-stock/test", follow_redirects=False).status_code == 303


def test_new_owner_without_records_learns_from_the_sample_stall(client):
    c = TestClient(client.app)
    c.post("/signup", data={**SIGNUP, "email": "new@example.invalid"})
    c.post("/diagnostic", data={"q1": "1", "q2": "1", "q3": "0", "q4": "1", "q5": "0", "q6": "1"})
    page = c.get("/learn/l1-margin").text
    assert "An example from the sample stall" in page and "Record a few normal days" in page
    assert "using the sample stall's numbers" in c.get("/learn/l1-margin/test").text


def test_number_check_reads_commas_as_punctuation_or_grouping():
    assert numbers_in("costs ₹5, and ₹1,500 came in.") == ["₹5", "₹1,500"]
