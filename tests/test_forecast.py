from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.calc import ItemDay
from app.forecast import DayRecord, DemandRange, NotEnoughDays, demand_range, nearest_rank, ran_out

D = Decimal
START = date(2026, 11, 2)


def bun_day(i: int, sold: int, bought: int = 20, day_type: str = "normal", sold_out: bool = False) -> DayRecord:
    left = bought - sold
    line = ItemDay("bun", D("5"), D("8"), bought=bought, sold=sold, left=left, sold_out=sold_out)
    return DayRecord(START + timedelta(days=i), day_type, (line,))


def history(sales, **kw):
    return [bun_day(i, s, **kw) for i, s in enumerate(sales)]


PROPOSAL = [12, 14, 15, 13, 16, 14, 12, 15, 14, 13]


@pytest.mark.parametrize("share, expected", [("0.2", 12), ("0.375", 13), ("0.5", 14), ("0.8", 15), ("1", 16)])
def test_nearest_rank(share, expected):
    assert nearest_rank(PROPOSAL, share) == expected


def test_nearest_rank_rejects_bad_share():
    with pytest.raises(ValueError):
        nearest_rank(PROPOSAL, "0")


def test_demand_range_for_proposal_buns():
    r = demand_range(history(PROPOSAL), "bun", "normal")
    assert isinstance(r, DemandRange)
    assert (r.low, r.typical, r.high) == (12, 14, 15)
    assert r.mean_sales == D("13.8")
    assert r.days_used == 10
    assert not r.understated


def test_too_few_days_refuses():
    r = demand_range(history(PROPOSAL[:6]), "bun", "normal")
    assert r == NotEnoughDays("bun", "normal", 6, 7)


def test_only_same_kind_of_day_is_used():
    h = history(PROPOSAL) + [bun_day(20 + i, 20, day_type="market") for i in range(3)]
    r = demand_range(h, "bun", "normal")
    assert r.days_used == 10 and r.high == 15
    assert isinstance(demand_range(h, "bun", "market"), NotEnoughDays)


def test_window_keeps_most_recent_days():
    h = history([30] * 5 + PROPOSAL)
    r = demand_range(h, "bun", "normal", window=10)
    assert r.days_used == 10 and r.high == 15


def test_running_out_is_detected_with_or_without_flag():
    assert ran_out(ItemDay("bun", D("5"), D("8"), bought=20, sold=20, left=0))
    assert ran_out(ItemDay("bun", D("5"), D("8"), bought=20, sold=20, left=0, sold_out=True))
    assert not ran_out(ItemDay("bun", D("5"), D("8"), bought=20, sold=19, left=0))  # one unrecorded
    assert not ran_out(ItemDay("bun", D("5"), D("8"), bought=0, sold=0, left=0))


def test_ran_out_days_make_range_understated():
    h = history(PROPOSAL[:8]) + [bun_day(8, 20), bun_day(9, 20)]
    r = demand_range(h, "bun", "normal")
    assert r.ran_out_days == 2 and r.understated


def test_unordered_history_is_sorted():
    h = list(reversed(history([30] * 5 + PROPOSAL)))
    assert demand_range(h, "bun", "normal", window=10).high == 15
