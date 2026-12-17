"""Demand ranges from comparable past days.

Deliberately simple and explainable: no model, only the owner's own recorded days of
the same kind (normal or market). A day on which an item ran out only shows a lower
bound on demand, so such days are counted and reported, never hidden.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Sequence

from app.calc import ItemDay, mean

MIN_DAYS = 7  # starting assumption; tune after the owner trial
WINDOW = 20  # most recent comparable days used


@dataclass(frozen=True)
class DayRecord:
    """One confirmed day, ready for calculations."""

    day: date
    day_type: str
    lines: tuple[ItemDay, ...]

    def line(self, item: str) -> ItemDay | None:
        for ln in self.lines:
            if ln.item == item:
                return ln
        return None


@dataclass(frozen=True)
class ItemHistory:
    """One item's figures on the comparable days chosen, oldest first."""

    item: str
    day_type: str
    days: tuple[date, ...]
    lines: tuple[ItemDay, ...]

    @property
    def sales(self) -> list[int]:
        return [ln.sold for ln in self.lines]

    @property
    def bought(self) -> list[int]:
        return [ln.bought for ln in self.lines]

    @property
    def ran_out(self) -> list[bool]:
        return [ran_out(ln) for ln in self.lines]

    @property
    def ran_out_days(self) -> int:
        return sum(self.ran_out)


@dataclass(frozen=True)
class DemandRange:
    """What a typical comparable day looks like for one item."""

    item: str
    day_type: str
    days_used: int
    low: int  # 20th percentile of sales
    typical: int  # median of sales
    high: int  # 80th percentile of sales
    mean_sales: Decimal
    ran_out_days: int

    @property
    def understated(self) -> bool:
        """True when some days ran out, so real demand may be higher than shown."""
        return self.ran_out_days > 0


@dataclass(frozen=True)
class NotEnoughDays:
    item: str
    day_type: str
    days_found: int
    days_needed: int


def ran_out(line: ItemDay) -> bool:
    """An item ran out if marked sold out, or if everything available was sold."""
    return line.sold_out or (line.left == 0 and line.sold == line.opening + line.bought and line.sold > 0)


def nearest_rank(values: Sequence[int], share: Decimal | float) -> int:
    """Smallest recorded value with at least ``share`` of values at or below it."""
    if not values:
        raise ValueError("no values")
    share = Decimal(str(share))
    if not Decimal("0") < share <= Decimal("1"):
        raise ValueError(f"share must be in (0, 1], got {share}")
    ordered = sorted(values)
    rank = math.ceil(share * len(ordered))
    return ordered[max(rank, 1) - 1]


def item_history(history: Sequence[DayRecord], item: str, day_type: str, window: int = WINDOW) -> ItemHistory:
    """The most recent ``window`` days of the same kind on which the item was recorded."""
    picked = [(d.day, d.line(item)) for d in sorted(history, key=lambda r: r.day) if d.day_type == day_type]
    picked = [(day, ln) for day, ln in picked if ln is not None][-window:]
    return ItemHistory(
        item=item,
        day_type=day_type,
        days=tuple(day for day, _ in picked),
        lines=tuple(ln for _, ln in picked),
    )


def demand_range(
    history: Sequence[DayRecord], item: str, day_type: str, *, min_days: int = MIN_DAYS, window: int = WINDOW
) -> DemandRange | NotEnoughDays:
    """Typical sales on comparable days, or a refusal when there are too few days."""
    h = item_history(history, item, day_type, window)
    if len(h.lines) < min_days:
        return NotEnoughDays(item, day_type, len(h.lines), min_days)
    sales = h.sales
    return DemandRange(
        item=item,
        day_type=day_type,
        days_used=len(sales),
        low=nearest_rank(sales, "0.2"),
        typical=nearest_rank(sales, "0.5"),
        high=nearest_rank(sales, "0.8"),
        mean_sales=mean(sales),
        ran_out_days=h.ran_out_days,
    )
