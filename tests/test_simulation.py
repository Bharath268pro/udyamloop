import json

import pytest
from sqlmodel import Session, select

from app import simulation
from app.cards import numbers_in
from app.records import GeneratedText, make_engine
from app.sample import load_diary
from app.writer import ClaudeWriter, TemplateWriter, check_numbers, personalized_example

LABELS = {"bun": "Bun", "puff": "Puff", "tea": "Tea", "biscuit": "Biscuit packet"}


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


def test_grading_and_weak_topics():
    qs = [{"topic": t, "answer": i % 3} for i, t in enumerate(("a", "b", "c", "d"))]
    all_right = {f"q{i}": str(q["answer"]) for i, q in enumerate(qs)}
    assert simulation.grade(qs, all_right)[0] == 4
    assert simulation.grade(qs, {**all_right, "q1": "0"}) == (3, ["b"], [1]) and simulation.passed(3, 4)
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
        facts={"skill": skill}, fixed=fixed, allowed=allowed, language=language), fixed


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


def test_number_check_reads_commas_as_punctuation_or_grouping():
    assert numbers_in("costs ₹5, and ₹1,500 came in.") == ["₹5", "₹1,500"]
