"""Recommendation rules. Code chooses and costs every action; a language model only words it.

Rule 1, how many to buy, for items bought or made once a day and thrown away at closing.
Items made as needed (tea brewed in rounds) are skipped: running short of them is not a lost sale.

    target share = margin ÷ price          (bun: ₹3 ÷ ₹8 = 0.375)
    suggested    = smallest past sale that at least that share of comparable days did not exceed

A missed sale loses the margin; a leftover loses the cost. When the margin is the smaller
loss, buy below the average. The suggestion is checked by replaying past days: what the
item would have earned at the current and the suggested quantity.

Items that ran out on half or more of the days cannot be read this way, because sales hide
the real demand. For them the rule suggests a small, costed trial of buying more.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal, Sequence

from app.calc import ZERO, mean
from app.forecast import MIN_DAYS, WINDOW, DayRecord, DemandRange, demand_range, item_history, nearest_rank

Kind = Literal["buy_less", "try_more", "keep", "need_more_days", "not_applicable"]

MIN_DAILY_GAIN = Decimal("5")  # rupees a day below which a change is not worth a card (assumption)
RAN_OUT_SHARE_FOR_TRIAL = Decimal("0.5")


@dataclass(frozen=True)
class PurchaseFinding:
    item: str
    day_type: str
    kind: Kind
    reason: str
    days_used: int
    current_qty: int | None = None
    suggested_qty: int | None = None
    unit_cost: Decimal | None = None
    price: Decimal | None = None
    target_share: Decimal | None = None
    demand: DemandRange | None = None
    ran_out_days: int = 0
    avg_leftover: Decimal | None = None
    avg_leftover_cost: Decimal | None = None
    replay_now: Decimal | None = None
    replay_suggested: Decimal | None = None
    trial_worst_case: Decimal | None = None
    trial_best_case: Decimal | None = None
    estimated: bool = False
    assumptions: tuple[str, ...] = field(default_factory=tuple)

    @property
    def unit_margin(self) -> Decimal | None:
        if self.price is None or self.unit_cost is None:
            return None
        return self.price - self.unit_cost

    @property
    def daily_gain(self) -> Decimal | None:
        if self.replay_now is None or self.replay_suggested is None:
            return None
        return self.replay_suggested - self.replay_now

    @property
    def actionable(self) -> bool:
        return self.kind in ("buy_less", "try_more")

    def figures(self) -> dict[str, Decimal | int]:
        """Every number a message about this finding may quote. The number checker uses this."""
        out: dict[str, Decimal | int] = {"days_used": self.days_used, "ran_out_days": self.ran_out_days}
        for name in (
            "current_qty", "suggested_qty", "unit_cost", "price", "unit_margin", "target_share",
            "avg_leftover", "avg_leftover_cost", "replay_now", "replay_suggested", "daily_gain",
            "trial_worst_case", "trial_best_case",
        ):
            value = getattr(self, name)
            if value is not None:
                out[name] = value
        if self.demand is not None:
            out.update(demand_low=self.demand.low, demand_typical=self.demand.typical, demand_high=self.demand.high)
        return out


def replay(sales: Sequence[int], qty: int, price: Decimal, unit_cost: Decimal) -> Decimal:
    """Average daily earnings had ``qty`` been bought every day, leftovers thrown away."""
    return mean([min(s, qty) * price - qty * unit_cost for s in sales])


def trial_step(current: int) -> int:
    """Extra units for a trial: one for small quantities, about a tenth for larger ones."""
    return 1 if current <= 10 else math.ceil(current / 10)


def purchase_finding(
    history: Sequence[DayRecord], item: str, day_type: str = "normal", *, min_days: int = MIN_DAYS, window: int = WINDOW
) -> PurchaseFinding:
    h = item_history(history, item, day_type, window)
    n = len(h.lines)
    if n == 0:
        return PurchaseFinding(item, day_type, "need_more_days", "no_days", 0)
    latest = h.lines[-1]
    if not latest.perishable:
        return PurchaseFinding(item, day_type, "not_applicable", "item_keeps", n)
    if not latest.made_once_a_day:
        return PurchaseFinding(item, day_type, "not_applicable", "made_as_needed", n)
    if n < min_days:
        return PurchaseFinding(item, day_type, "need_more_days", "too_few_days", n)

    price, cost = latest.price, latest.unit_cost
    margin = price - cost
    if margin <= ZERO:
        return PurchaseFinding(item, day_type, "not_applicable", "no_margin", n, price=price, unit_cost=cost)

    sales = h.sales
    current = nearest_rank(h.bought, "0.5")
    rng = demand_range(history, item, day_type, min_days=min_days, window=window)
    if not isinstance(rng, DemandRange):  # cannot happen: same days, same minimum
        raise RuntimeError(f"demand range unavailable for {item} with {n} days")
    avg_left = mean([ln.left for ln in h.lines])
    assumptions = ["leftovers_thrown_away", "current_price_for_all_days"]
    if h.ran_out_days:
        assumptions.append("ran_out_days_understate_demand")
    if latest.cost_estimated:
        assumptions.append("cost_is_estimate")
    common = dict(
        days_used=n,
        current_qty=current,
        unit_cost=cost,
        price=price,
        target_share=margin / price,
        demand=rng,
        ran_out_days=h.ran_out_days,
        avg_leftover=avg_left,
        avg_leftover_cost=avg_left * cost,
        estimated=latest.cost_estimated,
        assumptions=tuple(assumptions),
    )

    if Decimal(h.ran_out_days) / n >= RAN_OUT_SHARE_FOR_TRIAL:
        step = trial_step(current)
        return PurchaseFinding(
            item, day_type, "try_more", "often_ran_out",
            suggested_qty=current + step,
            trial_worst_case=step * cost,
            trial_best_case=step * margin,
            **common,
        )

    suggested = nearest_rank(sales, margin / price)
    now, then = replay(sales, current, price, cost), replay(sales, suggested, price, cost)
    if suggested < current and then - now >= MIN_DAILY_GAIN:
        return PurchaseFinding(
            item, day_type, "buy_less", "leftovers_cost_more_than_missed_sales",
            suggested_qty=suggested, replay_now=now, replay_suggested=then, **common,
        )
    if suggested > current:
        step = suggested - current
        return PurchaseFinding(
            item, day_type, "try_more", "missed_sales_cost_more_than_leftovers",
            suggested_qty=suggested,
            trial_worst_case=step * cost,
            trial_best_case=step * margin,
            replay_now=now, replay_suggested=then,
            **common,
        )
    return PurchaseFinding(
        item, day_type, "keep", "close_to_best",
        suggested_qty=current, replay_now=now, replay_suggested=now, **common,
    )


def purchase_findings(history: Sequence[DayRecord], day_type: str = "normal") -> list[PurchaseFinding]:
    items = sorted({ln.item for d in history for ln in d.lines})
    return [purchase_finding(history, it, day_type) for it in items]


def pick_one(findings: Sequence[PurchaseFinding]) -> PurchaseFinding | None:
    """The single finding for today's card.

    Order: a "buy less" change with the largest daily gain; otherwise the trial for the
    item that ran out most often. Ties go to the item name, so the choice is repeatable.
    """
    less = [f for f in findings if f.kind == "buy_less"]
    if less:
        return max(less, key=lambda f: (f.daily_gain, f.item))
    more = [f for f in findings if f.kind == "try_more"]
    if more:
        return max(more, key=lambda f: (Decimal(f.ran_out_days) / f.days_used, f.trial_best_case, f.item))
    return None
