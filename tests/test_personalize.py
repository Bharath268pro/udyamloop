"""The business profile, the personal examples and the module tests."""

import json
import re
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import learning, personalize
from app.cards import numbers_in
from app.config import Settings
from app.main import create_app
from app.records import BusinessProfile, Placement, SkillEvidence, TestAttempt, make_engine
from app.writer import ClaudeWriter, TemplateWriter

# Test values only.
SIGNUP = {"name": "Asha", "email": "asha@example.invalid", "password": "test-only-pass", "language": "en", "consent": "on"}
STAGE = {"s1": "0", "s2": "0", "s3": "0", "s4": "0"}
MONEY_WRONG = {"q1": "1", "q2": "1", "q3": "0", "q4": "1", "q5": "0", "q6": "1"}
PICKLE = {"biz_kind": "preserves", "biz_product": "Mango pickle", "biz_unit": "jar", "biz_price": "150",
          "biz_cost": "90", "biz_weekly": "20", "biz_dream": "shop", "biz_vision": "A shop in my village"}
KURTI = {**PICKLE, "biz_kind": "stitched", "biz_product": "Cotton kurti", "biz_unit": "piece", "biz_price": "450",
         "biz_cost": "280", "biz_weekly": "6"}
KINDS = sorted(personalize.sectors()["kinds"])
MODULES = [m for lv in learning.course()["levels"] for m in lv["modules"]]
AMOUNTS = [(None, None, None), (15000, 9000, 20), (10000, 10000, 5), (20000, 19900, 1), (1250, 800, 40), (45000, None, 3)]


def made(kind="preserves", price=15000, cost=9000, weekly=20, product="Mango pickle"):
    return BusinessProfile(owner_id=1, kind=kind, product=product, unit=personalize.sectors()["kinds"][kind]["unit"],
                           price_paise=price, cost_paise=cost, weekly=weekly, dream="shop")


def module(module_id):
    return learning.module(module_id)[1]


# ---- content ------------------------------------------------------------------------

def pairs(node):
    """Every [English, Hindi] text inside a module."""
    if isinstance(node, dict):
        for v in node.values():
            yield from pairs(v)
    elif isinstance(node, list):
        if node and all(isinstance(x, str) for x in node):
            yield node
        else:
            for v in node:
                yield from pairs(v)


@pytest.mark.parametrize("m", MODULES, ids=lambda m: m["id"])
def test_every_module_is_complete_in_both_languages(m):
    assert len(m["sections"]) == 5 and len(m["questions"]) == 6 and len(m["outcomes"]) == 3
    assert len(m["tool"]["rows"]) >= 5 and len(m["terms"]) == 4
    assert {q["s"] for q in m["questions"]} >= {3, 4}  # the advanced sections are tested too
    for pair in pairs(m):
        assert len(pair) == 2 or (len(pair) == 1 and re.fullmatch(r"\{\w+\}|\d+%?", pair[0])), pair
        if len(pair) == 2:
            if re.search(r"[A-Za-z]", re.sub(r"\{\w+\}", "", pair[0])):  # words, not only figures
                assert re.search(r"[\u0900-\u097f]", pair[1]), pair
            assert set(re.findall(r"\{\w+\}", pair[0])) - {"{units}", "{unit}"} == \
                set(re.findall(r"\{\w+\}", pair[1])) - {"{units}", "{unit}"}, pair


@pytest.mark.parametrize("kind", KINDS)
def test_every_module_renders_for_every_business(kind):
    for price, cost, weekly in AMOUNTS:
        p = made(kind, price, cost, weekly, product="PRODUCT")
        for language in ("en", "hi"):
            for m in MODULES:
                shown = personalize.lesson(m, p, language)
                assert "PRODUCT" in " ".join(s["example"] for s in shown["sections"]) + shown["task"]
                for q in personalize.build_test(m, p, language, 3):
                    assert len(q.options) == len(set(q.options)) >= 3 and 0 <= q.answer < len(q.options)
                    assert "{" not in q.text + q.why + "".join(q.options)


def test_teaching_text_is_the_same_but_examples_differ():
    for m in MODULES:
        a = personalize.lesson(m, made(), "en")
        b = personalize.lesson(m, made("stitched", 45000, 28000, 6, "Cotton kurti"), "en")
        assert a["title"] == b["title"]
        assert [(s["heading"], s["text"]) for s in a["sections"]] == [(s["heading"], s["text"]) for s in b["sections"]]
        assert all(x["example"] != y["example"] for x, y in zip(a["sections"], b["sections"]))


# ---- numbers --------------------------------------------------------------------------

def right_answers(module_id, p=None):
    return [q.options[q.answer] for q in personalize.build_test(module(module_id), p or made(), "en", 5)]


def test_calculated_answers():
    """Worked by hand for a jar sold at 150, costing 90, 20 a week (margin 60)."""
    assert right_answers("l1-margin")[:2] == ["₹60", "₹1,200"]
    assert right_answers("l1-margin")[3] == "₹51"  # cost rises by 9
    assert right_answers("l1-stock")[:2] == ["5", "₹450"]
    assert right_answers("l1-records")[0] == "₹3,000"
    assert right_answers("l2-customers")[0] == "₹720"
    assert right_answers("l2-marketing")[0] == "5"  # poster 300
    assert right_answers("l2-money")[0] == "40"  # fixed costs 2,400
    assert right_answers("l2-markets")[1] == "₹36"  # shop price 126
    assert right_answers("l3-funding")[0] == "₹3,600"  # 4,800 less 1,200
    assert right_answers("l3-supply")[0] == "₹540"  # 60 jars, 9 each
    assert right_answers("l3-export")[0] == "₹164"  # 90 + 14 + 60



def test_calculated_answers_in_the_advanced_sections():
    """The same jar: 5 more a week when busy, 14 in a slow week, 15 off as a discount."""
    assert right_answers("l1-idea")[5] == "200"
    assert right_answers("l1-margin")[5] == "₹45"
    assert right_answers("l1-stock")[4] == "₹840"
    assert right_answers("l1-records")[4] == "₹4,800"  # 12,000 less 7,200
    assert right_answers("l2-marketing")[5] == "₹30"  # 300 for 10 customers
    assert right_answers("l3-expand")[4] == "20"
    assert right_answers("l3-funding")[4] == "₹1,309"  # 14,400 less 13,091
    assert right_answers("l3-supply")[4] == "45"  # two weeks of 20, and 5 for safety
    assert right_answers("l3-export")[5] == "₹41"  # 205 less 164


def test_tool_is_filled_in_for_the_business():
    rows = dict(personalize.lesson(module("l1-margin"), made(), "en")["tool"]["rows"])
    assert rows["Margin"] == "₹60 (40% of the price)" and rows["Earned each week, before fixed costs"] == "₹1,200"
    page = browser().get("/learn/l1-idea").text
    assert "Your one-page business model" in page and "Value proposition" in page and "What you will be able to do" in page


def test_a_discount_always_needs_more_sales():
    for price, cost, weekly in AMOUNTS:
        v = personalize.slots(made(price=price, cost=cost, weekly=weekly), "en")
        assert int(v["disc_n"]) > int(v["n"])

@pytest.mark.parametrize("price, cost, weekly, source", [
    (15000, 9000, 20, "own"), (15000, 9000, None, "part"), (None, None, None, "typical"), (None, None, 8, "part"),
    (20000, None, 5, "part"), (None, 5000, 5, "part"), (9000, 9000, 5, "loss"), (5000, 9000, 5, "loss")])
def test_figures_always_leave_a_margin(price, cost, weekly, source):
    f = personalize.figures(made(price=price, cost=cost, weekly=weekly))
    assert f.source == source and f.price > f.cost > 0


def test_selling_at_a_loss_is_pointed_out():
    shown = personalize.lesson(module("l1-margin"), made(price=5000, cost=9000), "en")
    assert "costs ₹90 to make and sells for ₹50" in shown["sections"][0]["example"]


def test_rupees_use_indian_grouping():
    assert [personalize.rupees(Decimal(x)) for x in ("5", "4.5", "1500", "150000", "12345678")] == \
        ["₹5", "₹4.50", "₹1,500", "₹1,50,000", "₹1,23,45,678"]
    assert numbers_in("about ₹1,50,000 a year.") == ["₹1,50,000"]


# ---- the form ---------------------------------------------------------------------------

@pytest.mark.parametrize("field, value", [
    ("biz_kind", "rockets"), ("biz_product", " "), ("biz_product", "x" * 41), ("biz_unit", ""), ("biz_dream", ""),
    ("biz_price", "abc"), ("biz_price", "-5"), ("biz_price", "NaN"), ("biz_cost", "1.234"), ("biz_cost", "1e99"),
    ("biz_weekly", "2.5"), ("biz_weekly", "0"), ("biz_vision", "x" * 301)])
def test_bad_business_answers_are_named(field, value):
    assert personalize.check(personalize.ProfileForm.from_fields({**PICKLE, field: value})) == [field[4:]]


def test_numbers_may_be_left_empty_or_typed_with_symbols():
    empty = {**PICKLE, "biz_price": "", "biz_cost": "", "biz_weekly": ""}
    assert personalize.check(personalize.ProfileForm.from_fields(empty)) == []
    assert personalize.check(personalize.ProfileForm.from_fields({**PICKLE, "biz_price": "₹1,500.50"})) == []


# ---- the pages ----------------------------------------------------------------------------

def browser(writer=None, **answers):
    engine = make_engine("sqlite://")
    c = TestClient(create_app(Settings(database_url="unused"), engine=engine, today=lambda: date(2026, 12, 13),
                              writer=writer or TemplateWriter()))
    c.engine = engine
    c.post("/signup", data=SIGNUP)
    r = c.post("/diagnostic", data={**STAGE, **MONEY_WRONG, **PICKLE, **answers}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/level"
    return c


def take_test(c, module_id, right=True):
    page = c.get(f"/learn/{module_id}/test").text
    attempt = int(re.search(rf"/learn/{module_id}/test/(\d+)", page).group(1))
    with Session(c.engine) as s:
        qs = json.loads(s.get(TestAttempt, attempt).questions_json)
    answers = {f"q{i}": str(q["answer"] if right else (q["answer"] + 1) % len(q["options"])) for i, q in enumerate(qs)}
    return c.post(f"/learn/{module_id}/test/{attempt}", data=answers), attempt


def test_two_owners_get_the_same_module_with_their_own_examples():
    a, b = browser().get("/learn/l1-idea").text, browser(**KURTI).get("/learn/l1-idea").text
    assert "Start with the customer&#39;s need" in a and "Start with the customer&#39;s need" in b
    assert "Your product is Mango pickle" in a and "Your product is Cotton kurti" in b
    assert "a shop or workshop of your own" in a


def test_course_page_shows_her_product_and_vision():
    page = browser().get("/learn").text
    assert "Mango pickle" in page and "A shop in my village" in page and "Module 6" in page


def test_typed_text_is_escaped():
    c = browser(biz_product="<b>x</b>", biz_vision="<script>alert(1)</script>")
    for path in ("/learn", "/learn/l1-idea", "/learn/l1-idea/test", "/business"):
        page = c.get(path).text
        assert "<b>x</b>" not in page and "<script>alert" not in page


def test_braces_in_a_product_name_are_harmless():
    assert "{cost} {x}" in browser(biz_product="{cost} {x}").get("/learn/l1-idea").text


def test_incomplete_test_keeps_what_was_typed():
    c = browser()
    r = c.post("/diagnostic", data={**STAGE, **MONEY_WRONG, **PICKLE, "biz_price": "lots", "biz_product": "Lemon pickle"})
    assert r.status_code == 422 and "Price: please type an amount" in r.text and 'value="Lemon pickle"' in r.text


def test_passing_a_module_test_opens_the_next_module():
    c = browser()
    assert c.get("/learn/l1-product", follow_redirects=False).status_code == 303
    r, _ = take_test(c, "l1-idea")
    assert "6 of 6 right" in r.text and "You passed" in r.text and 'href="/learn/l1-product"' in r.text
    assert c.get("/learn/l1-product", follow_redirects=False).status_code == 200


def test_failing_names_the_parts_to_read_and_explains_the_answers():
    c = browser()
    r, attempt = take_test(c, "l1-idea", right=False)
    assert "0 of 6 right" in r.text and "Test small, then improve" in r.text and "stronger evidence" in r.text
    assert c.get("/learn/l1-product", follow_redirects=False).status_code == 303
    with Session(c.engine) as s:
        qs = json.loads(s.get(TestAttempt, attempt).questions_json)
    again = c.post(f"/learn/l1-idea/test/{attempt}", data={f"q{i}": str(q["answer"]) for i, q in enumerate(qs)})
    assert "0 of 6 right" in again.text  # graded once


def test_whole_course_can_be_finished():
    c = browser()
    for m in MODULES:
        assert c.get(f"/learn/{m['id']}", follow_redirects=False).status_code == 200, m["id"]
        r, _ = take_test(c, m["id"])
        assert "You passed" in r.text
    assert "finished every module" in c.get("/learn").text
    with Session(c.engine) as s:
        shown = s.exec(select(SkillEvidence).where(SkillEvidence.source == "module_test")).all()
        assert {e.skill for e in shown} == {"margin", "stock", "records"}


def test_someone_elses_attempt_is_refused():
    c = browser()
    _, attempt = take_test(c, "l1-idea", right=False)
    other = TestClient(c.app)
    other.post("/signup", data={**SIGNUP, "email": "ravi@example.invalid"})
    other.post("/diagnostic", data={**STAGE, **MONEY_WRONG, **PICKLE})
    r = other.post(f"/learn/l1-idea/test/{attempt}", data={}, follow_redirects=False)
    assert r.status_code == 303


def test_course_is_in_hindi_when_chosen():
    c = browser()
    c.post("/language", data={"language": "hi"})
    page = c.get("/learn/l1-idea").text
    assert "ग्राहक की ज़रूरत से शुरू करें" in page and "Start with the customer" not in page and 'data-lang="hi-IN"' in page
    r, _ = take_test(c, "l1-idea")
    assert "6 में से 6 सही" in r.text


def test_changing_the_business_changes_the_examples():
    c = browser()
    assert c.post("/business", data={**KURTI, "biz_cost": "x"}).status_code == 422
    c.post("/business", data=KURTI)
    page = c.get("/learn/l1-idea").text
    assert "Cotton kurti" in page and "Mango pickle" not in page


def test_owner_placed_before_the_business_questions_is_asked_only_those():
    c = browser()
    with Session(c.engine) as s:
        s.delete(s.exec(select(BusinessProfile)).one())
        s.commit()
        assert s.exec(select(Placement)).one()
    assert c.get("/learn", follow_redirects=False).headers["location"] == "/business"


# ---- wording by a model (a stand-in client, not a real model) ---------------------------------

class FakeClient:
    def __init__(self, reply):
        self.reply, self.calls = reply, []
        self.beta = self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        block = type("Block", (), {"type": "text", "text": self.reply})()
        return type("Response", (), {"content": [block], "stop_reason": "end_turn"})()


@pytest.mark.parametrize("reply, used", [
    ("First one.\n\nSecond one.\n\nThird one at ₹150.\n\nFourth one.\n\nFifth one.", True),
    ("Only one example.", False),  # an example is missing
    ("First.\n\nSecond.\n\nThird.\n\nFourth.\n\nEarn ₹99,999!", False),  # an invented number
])
def test_model_wording_is_used_only_when_complete_and_its_numbers_check(reply, used):
    client = FakeClient(reply)
    page = browser(writer=ClaudeWriter(client=client, model="test")).get("/learn/l1-idea").text
    assert ("worded by AI" in page) == used and ("First" in page) == used
    assert ("Your product is Mango pickle" in page) != used
    sent = client.calls[0]["messages"][0]["content"]
    assert "A shop in my village" in sent and "Asha" not in sent and "example.invalid" not in sent
