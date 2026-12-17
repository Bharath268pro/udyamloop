from decimal import Decimal

import pytest

from app.calc import (
    EntryError,
    ItemDay,
    day_summary,
    format_rupees,
    item_result,
    mean,
)

D = Decimal


def bun(bought: int = 20, sold: int = 14, left: int = 6, **kw) -> ItemDay:
    return ItemDay(item="bun", unit_cost=D("5"), price=D("8"), bought=bought, sold=sold, left=left, **kw)


def test_bun_example_from_proposal():
    r = item_result(bun())
    assert r.revenue == D("112")
    assert r.purchase_cost == D("100")
    assert r.unit_margin == D("3")
    assert r.contribution == D("42")
    assert r.margin_share == D("0.375")
    assert r.leftover_cost == D("30")
    assert r.wasted_cost == D("30")
    assert r.unrecorded_units == 0


def test_proposal_table_twenty_buns_earns_about_ten_rupees_a_day():
    sales = [12, 14, 15, 13, 16, 14, 12, 15, 14, 13]
    earnings = [day_summary([bun(20, s, 20 - s)]).cash_after_purchases for s in sales]
    assert mean(sales) == D("13.8")
    assert mean(earnings) == D("10.4")


def test_non_perishable_leftover_is_not_waste():
    r = item_result(
        ItemDay("biscuit", D("9"), D("10"), bought=0, sold=4, left=20, opening=24, perishable=False)
    )
    assert r.leftover_cost == D("180")
    assert r.wasted_cost == D("0")
    assert r.purchase_cost == D("0")


def test_unrecorded_units_are_counted_and_costed():
    tea = ItemDay("tea", D("4.50"), D("10"), bought=50, sold=44, left=4, cost_estimated=True)
    r = item_result(tea)
    assert r.unrecorded_units == 2
    assert r.unrecorded_cost == D("9.00")
    assert r.estimated is True


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(bought=20, sold=15, left=6),
        dict(bought=-1, sold=0, left=0),
        dict(bought=20, sold=20, left=0, opening=-1),
        dict(bought=20, sold=19, left=1, sold_out=True),
    ],
)
def test_impossible_entries_raise(kwargs):
    with pytest.raises(EntryError):
        item_result(bun(**kwargs))


def test_fractional_count_raises():
    with pytest.raises(EntryError):
        item_result(ItemDay("bun", D("5"), D("8"), bought=20, sold=14.5, left=5))  # type: ignore[arg-type]


def test_negative_margin_is_flagged_not_rejected():
    r = item_result(ItemDay("chai special", D("12"), D("10"), bought=10, sold=10, left=0))
    assert r.negative_margin
    assert r.contribution == D("-20")


def test_free_item_has_no_margin_share():
    assert item_result(ItemDay("water", D("0"), D("0"), bought=5, sold=5, left=0)).margin_share is None


def test_day_summary_totals_and_estimate_flag():
    tea = ItemDay("tea", D("4.50"), D("10"), bought=50, sold=44, left=4, cost_estimated=True)
    s = day_summary([bun(), tea])
    assert s.revenue == D("552")
    assert s.purchase_cost == D("325.00")
    assert s.contribution == D("284.00")
    assert s.wasted_cost == D("48.00")
    assert s.unrecorded_cost == D("9.00")
    assert s.cash_after_purchases == D("227.00")
    assert s.estimated is True


def test_same_item_twice_in_a_day_raises():
    with pytest.raises(EntryError):
        day_summary([bun(), bun()])


@pytest.mark.parametrize(
    "amount, shown",
    [("31", "₹31"), ("31.00", "₹31"), ("4.5", "₹4.50"), ("1234.567", "₹1,234.57"), ("-12", "-₹12"), ("0.005", "₹0.01")],
)
def test_format_rupees(amount, shown):
    assert format_rupees(D(amount)) == shown
