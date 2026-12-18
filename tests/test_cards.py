from dataclasses import replace

import pytest

from app.cards import Card, make_card, numbers_in, unquoted_numbers
from app.forecast import DayRecord
from app.recommend import purchase_finding, purchase_findings
from app.sample import load_diary

LABELS = {"bun": "Bun", "puff": "Puff", "tea": "Tea", "biscuit": "Biscuit packet"}


@pytest.fixture(scope="module")
def history():
    return load_diary().day_records()


def test_bun_card_wording_and_numbers(history):
    card = make_card(purchase_findings(history), LABELS)
    assert card.kind == "buy_less" and card.item == "bun"
    assert card.headline == "Bun: buy 13 tomorrow, not 20"
    text = card.text
    assert "About 6 were left over each day: about ₹31 thrown away every day." in text
    assert "Each one left over loses ₹5. Each one you could not sell loses ₹3." in text
    assert "about ₹37 a day instead of about ₹10" in text
    assert "You usually sell 14, most days between 12 and 15." in text
    assert card.note == "Based on 10 normal days you recorded."
    assert (card.current_qty, card.suggested_qty) == (20, 13)
    assert unquoted_numbers(card) == []


def test_puff_trial_card(history):
    findings = [f for f in purchase_findings(history) if f.item != "bun"]
    card = make_card(findings, LABELS)
    assert card.kind == "try_more"
    assert card.headline == "Puff: try 6 tomorrow instead of 5"
    assert "It ran out on 8 of your last 10 normal days." in card.text
    assert "Buying one extra for a few days will show you." in card.text
    assert "If the extra does not sell, you lose ₹12. If it sells, you earn ₹8 more." in card.text
    assert unquoted_numbers(card) == []


def test_estimated_cost_is_said_on_the_card(history):
    once = [
        DayRecord(d.day, d.day_type, tuple(replace(ln, made_once_a_day=True) if ln.item == "tea" else ln for ln in d.lines))
        for d in history
    ]
    card = make_card([purchase_finding(once, "tea")], LABELS)
    assert card.headline == "Tea: buy 45 tomorrow, not 50"
    assert "The cost is your own estimate." in card.note
    assert unquoted_numbers(card) == []


def test_market_day_asks_for_more_records(history):
    card = make_card(purchase_findings(history, "market"), LABELS, "market")
    assert card.kind == "keep_recording" and not card.actionable
    assert card.lines == ("After 7 market days I can suggest how many to buy. You have recorded 2 so far.",)
    assert unquoted_numbers(card) == []


def test_nothing_to_change():
    card = make_card([], LABELS)
    assert card.kind == "nothing_to_change" and not card.actionable
    assert unquoted_numbers(card) == []


def test_checker_catches_a_number_that_was_not_calculated():
    bad = Card("buy_less", "bun", "Bun: buy 12 tomorrow, not 20", (), "", 20, 13, {"a": "13", "b": "20"})
    assert unquoted_numbers(bad) == ["12"]


@pytest.mark.parametrize(
    "text, found",
    [("about ₹31 thrown away", ["₹31"]), ("₹1,234.50 and 7 days", ["₹1,234.50", "7"]), ("no numbers", [])],
)
def test_numbers_in(text, found):
    assert numbers_in(text) == found
