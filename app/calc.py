"""Deterministic business calculations for one stall.

Every amount the app shows an owner comes from here, never from a language model.
Money is held as ``Decimal`` rupees so that sums are exact. Functions are pure:
they take plain values and return plain values, with no database or network access.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Sequence

ZERO = Decimal("0")
PAISA = Decimal("0.01")


class EntryError(ValueError):
    """Raised when a recorded day cannot be true, such as selling more than was available."""


@dataclass(frozen=True)
class ItemDay:
    """What happened to one item on one day, as the owner confirmed it.

    ``bought`` counts units bought or prepared that day; ``opening`` counts units
    carried over from the day before (only for items that keep). ``left`` is what the
    owner says remained at closing. ``made_once_a_day`` is False for items the owner
    can make more of during the day, so running short is not a lost sale.
    """

    item: str
    unit_cost: Decimal
    price: Decimal
    bought: int
    sold: int
    left: int
    opening: int = 0
    perishable: bool = True
    cost_estimated: bool = False
    sold_out: bool = False
    made_once_a_day: bool = True  # False for items made as needed, such as tea brewed in rounds


@dataclass(frozen=True)
class ItemResult:
    """Calculated figures for one item on one day."""

    item: str
    revenue: Decimal
    purchase_cost: Decimal
    cost_of_sold: Decimal
    unit_margin: Decimal
    contribution: Decimal
    margin_share: Decimal | None
    leftover_units: int
    leftover_cost: Decimal
    wasted_cost: Decimal
    unrecorded_units: int
    unrecorded_cost: Decimal
    sold_out: bool
    estimated: bool

    @property
    def negative_margin(self) -> bool:
        return self.unit_margin < ZERO


@dataclass(frozen=True)
class DaySummary:
    """Totals across all items for one day."""

    items: tuple[ItemResult, ...]
    revenue: Decimal
    purchase_cost: Decimal
    contribution: Decimal
    wasted_cost: Decimal
    unrecorded_cost: Decimal
    estimated: bool

    @property
    def cash_after_purchases(self) -> Decimal:
        """Money taken minus money spent on stock that day."""
        return self.revenue - self.purchase_cost


def check_item_day(day: ItemDay) -> None:
    """Raise ``EntryError`` if the recorded figures are impossible."""
    for name in ("bought", "sold", "left", "opening"):
        value = getattr(day, name)
        if not isinstance(value, int) or isinstance(value, bool):
            raise EntryError(f"{day.item}: {name} must be a whole number, got {value!r}")
        if value < 0:
            raise EntryError(f"{day.item}: {name} cannot be negative, got {value}")
    if day.unit_cost < ZERO or day.price < ZERO:
        raise EntryError(f"{day.item}: cost and price cannot be negative")
    available = day.opening + day.bought
    if day.sold + day.left > available:
        raise EntryError(
            f"{day.item}: sold {day.sold} + left {day.left} is more than "
            f"the {available} available"
        )
    if day.sold_out and day.left > 0:
        raise EntryError(f"{day.item}: marked sold out but {day.left} left")


def item_result(day: ItemDay) -> ItemResult:
    """Calculate revenue, margin and losses for one item-day."""
    check_item_day(day)
    unit_margin = day.price - day.unit_cost
    unrecorded = day.opening + day.bought - day.sold - day.left
    leftover_cost = day.left * day.unit_cost
    return ItemResult(
        item=day.item,
        revenue=day.sold * day.price,
        purchase_cost=day.bought * day.unit_cost,
        cost_of_sold=day.sold * day.unit_cost,
        unit_margin=unit_margin,
        contribution=day.sold * unit_margin,
        margin_share=(unit_margin / day.price) if day.price > ZERO else None,
        leftover_units=day.left,
        leftover_cost=leftover_cost,
        wasted_cost=leftover_cost if day.perishable else ZERO,
        unrecorded_units=unrecorded,
        unrecorded_cost=unrecorded * day.unit_cost,
        sold_out=day.sold_out,
        estimated=day.cost_estimated,
    )


def day_summary(days: Iterable[ItemDay]) -> DaySummary:
    """Calculate every item for one day and add up the totals."""
    results = tuple(item_result(d) for d in days)
    names = [r.item for r in results]
    if len(names) != len(set(names)):
        raise EntryError("an item appears twice in the same day")
    return DaySummary(
        items=results,
        revenue=sum((r.revenue for r in results), ZERO),
        purchase_cost=sum((r.purchase_cost for r in results), ZERO),
        contribution=sum((r.contribution for r in results), ZERO),
        wasted_cost=sum((r.wasted_cost for r in results), ZERO),
        unrecorded_cost=sum((r.unrecorded_cost for r in results), ZERO),
        estimated=any(r.estimated for r in results),
    )


def mean(values: Sequence[int | Decimal]) -> Decimal:
    """Exact average of whole numbers or Decimals."""
    if not values:
        raise ValueError("mean of no values")
    return sum((Decimal(v) for v in values), ZERO) / len(values)


def format_rupees(amount: Decimal) -> str:
    """Format an amount the way the app shows it: whole rupees when exact, else paise.

    >>> format_rupees(Decimal("31"))
    '₹31'
    >>> format_rupees(Decimal("4.5"))
    '₹4.50'
    >>> format_rupees(Decimal("-12"))
    '-₹12'
    """
    rounded = amount.quantize(PAISA, rounding=ROUND_HALF_UP)
    sign = "-" if rounded < ZERO else ""
    rounded = abs(rounded)
    if rounded == rounded.to_integral_value():
        return f"{sign}₹{int(rounded):,}"
    return f"{sign}₹{rounded:,.2f}"
