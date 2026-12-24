"""Facts from the owner's recorded days, the example built from them, and test grading.

Module tests themselves are built in ``app.personalize`` from the business profile.
A language model never grades and never invents a number here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Sequence

from app.calc import format_rupees
from app.forecast import DayRecord, item_history, nearest_rank
from app.sample import load_diary

PASS_SHARE = Decimal("0.75")  # 3 of 4


@dataclass(frozen=True)
class ItemFacts:
    name: str
    label: str
    price: Decimal
    cost: Decimal
    usual_sold: int  # median sold on normal days
    low: int
    high: int
    usual_bought: int
    days: int

    @property
    def margin(self) -> Decimal:
        return self.price - self.cost


@dataclass(frozen=True)
class DayFacts:
    day: date
    item: str
    label: str
    bought: int
    sold: int
    left: int
    price: Decimal
    cost: Decimal


@dataclass(frozen=True)
class StallFacts:
    items: tuple[ItemFacts, ...]
    day: DayFacts | None
    from_sample: bool  # True when the owner's own records were not enough

    @property
    def main(self) -> ItemFacts:
        return self.items[0]

    @property
    def second(self) -> ItemFacts:
        return self.items[1] if len(self.items) > 1 else self.items[0]


def _item_facts(history: Sequence[DayRecord], name: str, label: str, min_days: int) -> ItemFacts | None:
    h = item_history(history, name, "normal")
    lines = [ln for ln in h.lines if ln.perishable and ln.made_once_a_day and ln.price > ln.unit_cost]
    if len(lines) < min_days:
        return None
    sold = [ln.sold for ln in lines]
    latest = lines[-1]
    return ItemFacts(
        name=name, label=label, price=latest.price, cost=latest.unit_cost,
        usual_sold=nearest_rank(sold, "0.5"), low=nearest_rank(sold, "0.2"), high=nearest_rank(sold, "0.8"),
        usual_bought=nearest_rank([ln.bought for ln in lines], "0.5"), days=len(lines),
    )


def stall_facts(history: Sequence[DayRecord], labels: dict[str, str], *, min_days: int = 3) -> StallFacts:
    """Facts from the owner's records, ranked by how many they sell; the sample stall if too few."""
    names = sorted({ln.item for d in history for ln in d.lines})
    items = [f for n in names if (f := _item_facts(history, n, labels.get(n, n), min_days)) is not None]
    from_sample = not items
    if from_sample:
        diary = load_diary()
        history = diary.day_records()
        labels = {it.name: it.label_en for it in diary.items}
        items = [f for n in ("bun", "puff") if (f := _item_facts(history, n, labels[n], min_days)) is not None]
    items.sort(key=lambda f: (-f.usual_sold * f.margin, f.name))
    main = items[0].name
    day = None
    for d in sorted(history, key=lambda r: r.day, reverse=True):
        ln = d.line(main)
        if ln is not None and d.day_type == "normal":
            day = DayFacts(d.day, main, items[0].label, ln.bought, ln.sold, ln.left, ln.price, ln.unit_cost)
            break
    return StallFacts(tuple(items), day, from_sample)


def grade(questions: Sequence[dict], answers: dict[str, str]) -> tuple[int, list[str], list[int]]:
    """(number right, weak topic keys in order, indexes answered wrong). Unanswered counts as wrong."""
    right, weak, wrong = 0, [], []
    for i, q in enumerate(questions):
        raw = answers.get(f"q{i}", "")
        ok = raw.isdigit() and int(raw) == q["answer"]
        right += ok
        if not ok:
            wrong.append(i)
            if q["topic"] not in weak:
                weak.append(q["topic"])
    return right, weak, wrong


def passed(right: int, total: int) -> bool:
    return total > 0 and Decimal(right) / total >= PASS_SHARE


# ---- the example from recorded days ------------------------------------------------

def example_facts(skill: str, f: StallFacts) -> tuple[str, dict[str, str]]:
    """The fixed-wording example for a lesson, and every number it may contain."""
    a, b = f.main, f.second
    if skill == "margin":
        text = (f"In your business: {a.label} sells for {format_rupees(a.price)} and costs {format_rupees(a.cost)}, "
                f"so each one earns {format_rupees(a.margin)}.")
        if b.name != a.name:
            text += (f" {b.label} earns {format_rupees(b.margin)} each. On a usual day {a.usual_sold} {a.label} earn "
                     f"{format_rupees(a.usual_sold * a.margin)}, and {b.usual_sold} {b.label} earn "
                     f"{format_rupees(b.usual_sold * b.margin)}.")
        numbers = [a.price, a.cost, a.margin, b.margin, a.usual_sold, b.usual_sold,
                   a.usual_sold * a.margin, b.usual_sold * b.margin]
    elif skill == "stock":
        left = max(a.usual_bought - a.usual_sold, 0)
        text = (f"In your business: on normal days you usually sell {a.usual_sold} {a.label}, most days between {a.low} "
                f"and {a.high}. You usually buy {a.usual_bought}, so about {left} are left. Each leftover loses "
                f"{format_rupees(a.cost)}; each missed sale loses {format_rupees(a.margin)}.")
        numbers = [a.usual_sold, a.low, a.high, a.usual_bought, left, a.cost, a.margin]
    else:
        d = f.day
        if d is None:
            text, numbers = f"In your business: write {a.label}'s three numbers at closing every day.", []
        else:
            missing = d.bought - d.sold - d.left
            text = (f"In your business on {d.day.day} {d.day.strftime('%b')}: you bought {d.bought} {d.label}, sold "
                    f"{d.sold}, and {d.left} were left. That is {d.sold + d.left}, so {missing} are not accounted for.")
            numbers = [d.day.day, d.bought, d.sold, d.left, d.sold + d.left, missing]
    if f.from_sample:
        text = text.replace("In your business", "At the sample stall", 1)
    allowed: dict[str, str] = {}
    for i, n in enumerate(numbers):
        for form in _forms(n):
            allowed[f"{i}:{form}"] = form
    return text, allowed


def _forms(n: Decimal | int) -> set[str]:
    """How a number may be written: 5, ₹5, 5.50, ₹5.50."""
    d = Decimal(n)
    out = {format_rupees(d), format_rupees(d).lstrip("₹").replace("-", "")}
    if d == d.to_integral_value():
        out.add(str(int(d)))
    else:
        out.add(f"{d:.2f}")
        out.add(f"{d.normalize()}")
    return out
