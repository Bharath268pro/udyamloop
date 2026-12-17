import copy
import json
from decimal import Decimal

import pytest

from app.calc import day_summary
from app.sample import DEFAULT_PATH, DiaryError, load_diary, parse_diary


@pytest.fixture(scope="module")
def raw() -> dict:
    with DEFAULT_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def test_diary_loads_and_is_marked_invented(raw):
    diary = load_diary()
    assert raw["invented"] is True
    assert "invented" in diary.business_name.lower()
    assert len(diary.days) == 12
    assert all(d.day.weekday() != 6 for d in diary.days)  # closed on Sundays


def test_bun_normal_days_match_proposal_example():
    diary = load_diary()
    sales = [ln.sold for d in diary.days if d.day_type == "normal" for ln in d.lines if ln.item == "bun"]
    assert sales == [12, 14, 15, 13, 16, 14, 12, 15, 14, 13]


def test_every_day_calculates():
    diary = load_diary()
    for day in diary.days:
        s = day_summary(diary.item_days(day))
        assert s.revenue > 0
        assert s.estimated is True  # tea cost is an estimate


def test_one_day_has_unrecorded_tea():
    diary = load_diary()
    gaps = [
        (d.day.isoformat(), r.unrecorded_units)
        for d in diary.days
        for r in day_summary(diary.item_days(d)).items
        if r.unrecorded_units
    ]
    assert gaps == [("2026-12-02", 2)]


def test_puffs_often_sell_out():
    diary = load_diary()
    sold_out = [ln for d in diary.days for ln in d.lines if ln.item == "puff" and ln.sold_out_time]
    assert len(sold_out) == 10


def test_unmarked_diary_is_rejected(raw):
    bad = copy.deepcopy(raw)
    bad["invented"] = False
    with pytest.raises(DiaryError):
        parse_diary(bad)


def test_float_money_is_rejected(raw):
    bad = copy.deepcopy(raw)
    bad["items"][0]["unit_cost"] = 4.5
    with pytest.raises(DiaryError):
        parse_diary(bad)


def test_broken_carry_over_is_rejected(raw):
    bad = copy.deepcopy(raw)
    biscuit = next(ln for ln in bad["days"][1]["lines"] if ln["item"] == "biscuit")
    biscuit["opening"] += 1
    biscuit["left"] += 1
    with pytest.raises(DiaryError, match="opening"):
        parse_diary(bad)


def test_oversold_day_is_rejected(raw):
    bad = copy.deepcopy(raw)
    bad["days"][0]["lines"][1]["sold"] = 25
    with pytest.raises(DiaryError):
        parse_diary(bad)


def test_item_prices_are_exact_decimals():
    diary = load_diary()
    assert diary.item("tea").unit_cost == Decimal("4.50")
    assert diary.item("biscuit").perishable is False


def test_tea_is_made_as_needed_and_reaches_calculations():
    diary = load_diary()
    assert diary.item("tea").made_once_a_day is False
    assert diary.item("bun").made_once_a_day is True
    tea = next(d for d in diary.item_days(diary.days[0]) if d.item == "tea")
    assert tea.made_once_a_day is False


def test_missing_made_once_a_day_is_rejected(raw):
    bad = copy.deepcopy(raw)
    del bad["items"][1]["made_once_a_day"]
    with pytest.raises(DiaryError, match="made_once_a_day"):
        parse_diary(bad)
