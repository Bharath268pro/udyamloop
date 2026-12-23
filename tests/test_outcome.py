from datetime import date, timedelta
from decimal import Decimal

from app.calc import ItemDay
from app.cards import unquoted_numbers
from app.forecast import DayRecord
from app.outcome import outcome, outcome_view

D = Decimal
START = date(2026, 12, 1)
PLAN = date(2026, 12, 11)


def bun(i, sold, bought=20, day_type="normal", sold_out=False):
    left = bought - sold
    line = ItemDay("bun", D("5"), D("8"), bought=bought, sold=sold, left=left, sold_out=sold_out)
    return DayRecord(START + timedelta(days=i), day_type, (line,))


BEFORE = [bun(i, s) for i, s in enumerate([12, 14, 15, 13, 16, 14, 12, 15, 14, 13])]


def test_waiting_when_no_day_after_the_plan():
    o = outcome(BEFORE, item="bun", day_type="normal", for_day=PLAN, planned_qty=13)
    assert o.status == "waiting" and o.after is None
    v = outcome_view(o, "Bun")
    assert v.headline == "Bun: your plan of 13 a day started 11 Dec"
    assert unquoted_numbers(v) == []


def test_early_with_two_days():
    h = BEFORE + [bun(10, 13, bought=13), bun(11, 13, bought=13, sold_out=True)]
    o = outcome(h, item="bun", day_type="normal", for_day=PLAN, planned_qty=13)
    assert o.status == "early" and o.after.days == 2 and o.kept_plan_days == 2
    assert o.before.days == 10 and o.before.avg_left == D("6.2") and o.before.avg_earnings == D("10.4")
    assert o.after.avg_left == 0 and o.after.ran_out_days == 2 and o.after.avg_earnings == D("39")
    v = outcome_view(o, "Bun")
    assert "You bought 13 on 2 of 2 normal days." in v.text
    assert "Left over each day: about 0 (₹0). Before: about 6 (₹31)." in v.text
    assert "Ran out on 2 of 2 days. Before: 0 of 10." in v.text
    assert "Bun earned about ₹39 a day. Before: about ₹10." in v.text
    assert v.note == "Too early to judge: wait for at least 3 normal days."
    assert unquoted_numbers(v) == []


def test_ready_and_plan_not_kept_every_day():
    h = BEFORE + [bun(10, 13, bought=13), bun(11, 12, bought=14), bun(12, 13, bought=13)]
    o = outcome(h, item="bun", day_type="normal", for_day=PLAN, planned_qty=13)
    assert o.status == "ready" and o.kept_plan_days == 2
    v = outcome_view(o, "Bun")
    assert "You bought 13 on 2 of 3 normal days." in v.text
    assert v.note.startswith("This compares days.")
    assert unquoted_numbers(v) == []


def test_other_day_types_and_later_plans_are_left_out():
    h = BEFORE + [bun(10, 13, bought=13), bun(11, 20, day_type="market"), bun(12, 13, bought=13), bun(13, 13, bought=15)]
    o = outcome(h, item="bun", day_type="normal", for_day=PLAN, planned_qty=13, until=START + timedelta(days=13))
    assert o.after.days == 2 and o.kept_plan_days == 2


def test_no_before_days_still_reads_cleanly():
    h = [bun(10, 13, bought=13)]
    v = outcome_view(outcome(h, item="bun", day_type="normal", for_day=PLAN, planned_qty=13), "Bun")
    assert "Before" not in v.text and unquoted_numbers(v) == []
