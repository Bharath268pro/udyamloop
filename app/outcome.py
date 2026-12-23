"""What happened after the owner acted on a card.

Compares comparable days (same day type) after the plan started with the comparable
days before it. This shows what changed; it does not prove the plan caused it, and the
wording says so. Pure functions: no database or network access.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal, Mapping, Sequence

from app.calc import mean
from app.cards import about_rupees, whole
from app.forecast import WINDOW, DayRecord, ran_out

MIN_AFTER_DAYS = 3  # fewer comparable days than this: show the figures, but say it is too early
Status = Literal["waiting", "early", "ready"]


@dataclass(frozen=True)
class PeriodStats:
    days: int
    avg_left: Decimal
    avg_left_cost: Decimal
    ran_out_days: int
    avg_earnings: Decimal  # sold × price − bought × cost, leftovers counted as lost


@dataclass(frozen=True)
class Outcome:
    item: str
    day_type: str
    for_day: date
    planned_qty: int
    status: Status
    before: PeriodStats | None
    after: PeriodStats | None
    kept_plan_days: int = 0


@dataclass(frozen=True)
class OutcomeView:
    """Fixed wording for the home page. Every number in ``text`` is one of ``quoted``."""

    headline: str
    lines: tuple[str, ...]
    note: str
    quoted: Mapping[str, str]

    @property
    def text(self) -> str:
        return "\n".join((self.headline, *self.lines, self.note))


def _stats(lines: Sequence) -> PeriodStats | None:
    if not lines:
        return None
    return PeriodStats(
        days=len(lines),
        avg_left=mean([ln.left for ln in lines]),
        avg_left_cost=mean([ln.left * ln.unit_cost for ln in lines]),
        ran_out_days=sum(ran_out(ln) for ln in lines),
        avg_earnings=mean([ln.sold * ln.price - ln.bought * ln.unit_cost for ln in lines]),
    )


def outcome(
    history: Sequence[DayRecord],
    *,
    item: str,
    day_type: str,
    for_day: date,
    planned_qty: int,
    until: date | None = None,
    window: int = WINDOW,
) -> Outcome:
    """Compare comparable days from ``for_day`` (up to ``until``, exclusive) with those before it."""
    same = sorted((d for d in history if d.day_type == day_type), key=lambda d: d.day)
    before = [d.line(item) for d in same if d.day < for_day and d.line(item) is not None][-window:]
    after = [
        d.line(item)
        for d in same
        if d.day >= for_day and (until is None or d.day < until) and d.line(item) is not None
    ]
    if not after:
        status: Status = "waiting"
    elif len(after) < MIN_AFTER_DAYS:
        status = "early"
    else:
        status = "ready"
    return Outcome(
        item=item,
        day_type=day_type,
        for_day=for_day,
        planned_qty=planned_qty,
        status=status,
        before=_stats(before),
        after=_stats(after),
        kept_plan_days=sum(ln.bought == planned_qty for ln in after),
    )


def _day_month(d: date) -> str:
    return f"{d.day} {d.strftime('%b')}"


def outcome_view(o: Outcome, label: str) -> OutcomeView:
    q: dict[str, str] = {"for_day": str(o.for_day.day), "planned_qty": str(o.planned_qty)}
    start = _day_month(o.for_day)
    if o.status == "waiting" or o.after is None:
        return OutcomeView(
            f"{label}: your plan of {q['planned_qty']} a day started {start}",
            (f"No {o.day_type} day has been entered since then. Enter the day's sales after closing.",),
            "",
            q,
        )

    a = o.after
    q.update(
        days=str(a.days),
        kept=str(o.kept_plan_days),
        after_left=str(whole(a.avg_left)),
        after_left_cost=about_rupees(a.avg_left_cost),
        after_ran=str(a.ran_out_days),
        after_earn=about_rupees(a.avg_earnings),
    )
    day_word = "day" if a.days == 1 else "days"
    lines = [f"You bought {q['planned_qty']} on {q['kept']} of {q['days']} {o.day_type} {day_word}."]
    b = o.before
    if b is not None:
        q.update(
            before_days=str(b.days),
            before_left=str(whole(b.avg_left)),
            before_left_cost=about_rupees(b.avg_left_cost),
            before_ran=str(b.ran_out_days),
            before_earn=about_rupees(b.avg_earnings),
        )
        lines += [
            f"Left over each day: about {q['after_left']} ({q['after_left_cost']}). "
            f"Before: about {q['before_left']} ({q['before_left_cost']}).",
            f"Ran out on {q['after_ran']} of {q['days']} {day_word}. Before: {q['before_ran']} of {q['before_days']}.",
            f"{label} earned about {q['after_earn']} a day. Before: about {q['before_earn']}.",
        ]
    else:
        lines += [
            f"Left over each day: about {q['after_left']} ({q['after_left_cost']}).",
            f"{label} earned about {q['after_earn']} a day.",
        ]
    if o.status == "early":
        q["min_days"] = str(MIN_AFTER_DAYS)
        note = f"Too early to judge: wait for at least {q['min_days']} {o.day_type} days."
    else:
        note = "This compares days. Weather, festivals and other changes also move sales."
    return OutcomeView(f"{label} since {start}: you planned {q['planned_qty']} a day", tuple(lines), note, q)


