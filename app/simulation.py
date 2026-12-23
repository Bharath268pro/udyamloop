"""Facts about the owner's own stall, and simulation test questions built from them.

Code computes every correct answer and every wrong option. A language model never
grades and never invents a number here. When the owner has not recorded enough, the
questions use the invented sample stall's numbers and say so.
"""

from __future__ import annotations

import random
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal
from typing import Sequence

from app.calc import format_rupees
from app.forecast import DayRecord, item_history, nearest_rank
from app.sample import load_diary

PASS_SHARE = Decimal("0.75")  # 3 of 4

TOPICS = {
    "unit_margin": "What one item earns",
    "compare_items": "Comparing items over a day",
    "cost_change": "When a cost goes up",
    "leftover_vs_missed": "Leftover or missed sale: which costs more",
    "use_history": "Using your usual sales",
    "leftover_cost": "What leftovers cost",
    "change_slowly": "Changing how many you buy",
    "three_numbers": "Made, sold and left must add up",
    "sales_money": "Money from sales",
    "cash_box": "Reading the cash box",
    "why_count": "Why count every day",
}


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


@dataclass
class Question:
    topic: str
    text: str
    options: list[str]
    answer: int
    facts: dict = field(default_factory=dict)


def _rupee_options(right: Decimal, wrong: Sequence[Decimal], rng: random.Random) -> tuple[list[str], int]:
    values = [right]
    for w in wrong:
        if w >= 0 and w not in values:
            values.append(w)
    shown = [format_rupees(v) for v in values]
    order = list(range(len(shown)))
    rng.shuffle(order)
    return [shown[i] for i in order], order.index(0)


def _count_options(right: int, wrong: Sequence[int], rng: random.Random) -> tuple[list[str], int]:
    values = [right] + [w for i, w in enumerate(wrong) if w >= 0 and w != right and w not in wrong[:i]]
    order = list(range(len(values)))
    rng.shuffle(order)
    return [str(values[i]) for i in order], order.index(0)


def _fixed(topic: str, text: str, options: list[str], answer: int) -> Question:
    return Question(topic, text, options, answer)


def margin_questions(f: StallFacts, rng: random.Random) -> list[Question]:
    a, b = f.main, f.second
    qs = []
    for it in (a, b) if a.name != b.name else (a,):
        opts, ans = _rupee_options(it.margin, [it.price, it.cost, it.price + it.cost], rng)
        qs.append(Question("unit_margin", f"Your {it.label} sells for {format_rupees(it.price)} and costs you "
                           f"{format_rupees(it.cost)}. How much do you keep from each one you sell?", opts, ans,
                           {"item": it.name}))
    if a.name != b.name:
        ea, eb = a.usual_sold * a.margin, b.usual_sold * b.margin
        right = a.label if ea > eb else b.label if eb > ea else "Both the same"
        options = [a.label, b.label, "Both the same"]
        qs.append(Question("compare_items", f"On a usual day you sell {a.usual_sold} {a.label} and {b.usual_sold} "
                           f"{b.label}. Which earns you more over the day?", options, options.index(right),
                           {"a": a.name, "b": b.name}))
    rise = Decimal("2")
    opts, ans = _rupee_options(a.margin - rise, [a.margin, a.margin + rise, a.price - rise], rng)
    if len(qs) < 3:
        qs.append(_fixed("unit_margin", f"Your {a.label} sells a lot but earns little each. What should you check first?",
                         ["Its price and what one costs you", "How many customers walk past", "The weather"], 0))
    qs.append(Question("cost_change", f"If what you pay for one {a.label} goes up by {format_rupees(rise)} and you "
                       f"keep the price at {format_rupees(a.price)}, what does each one earn now?", opts, ans,
                       {"item": a.name}))
    return qs[:4]


def stock_questions(f: StallFacts, rng: random.Random) -> list[Question]:
    a = f.main
    right = "A leftover one" if a.cost > a.margin else "A missed sale" if a.margin > a.cost else "They cost the same"
    options = ["A leftover one", "A missed sale", "They cost the same"]
    qs = [Question("leftover_vs_missed", f"A {a.label} left over at closing loses you {format_rupees(a.cost)}. "
                   f"One you could have sold but did not have loses you {format_rupees(a.margin)}. "
                   "Which loses you more?", options, options.index(right), {"item": a.name})]
    bought = max(a.usual_bought, a.usual_sold + 3)
    left = bought - a.usual_sold
    opts, ans = _count_options(left, [a.usual_sold, bought, bought + a.usual_sold], rng)
    qs.append(Question("use_history", f"On a normal day you usually sell {a.usual_sold} {a.label}. "
                       f"If you buy {bought}, how many are usually left at closing?", opts, ans,
                       {"item": a.name, "bought": bought}))
    k = max(left, 2)
    opts, ans = _rupee_options(k * a.cost, [k * a.price, k * a.margin, a.cost], rng)
    qs.append(Question("leftover_cost", f"If {k} {a.label} are left over and thrown away each day, how much money "
                       "is lost each day?", opts, ans, {"item": a.name, "left": k}))
    qs.append(_fixed("change_slowly", f"You think you buy too many {a.label}. What is a sensible way to change?",
                     ["Buy a few fewer for several days and note when you run out",
                      "Cut it by half tomorrow", "Change the number every day at random"], 0))
    return qs


def records_questions(f: StallFacts, rng: random.Random) -> list[Question]:
    d = f.day
    if d is None:
        a = f.main
        d = DayFacts(date(2026, 12, 1), a.name, a.label, a.usual_bought, a.usual_sold,
                     max(a.usual_bought - a.usual_sold - 1, 0), a.price, a.cost)
    missing = d.bought - d.sold - d.left
    when = f"On {d.day.day} {d.day.strftime('%b')}"
    opts, ans = _count_options(missing, [missing + 1, d.left, d.bought - d.sold], rng)
    qs = [Question("three_numbers", f"{when} you bought {d.bought} {d.label}, sold {d.sold}, and wrote that {d.left} "
                   "were left. How many are not accounted for?", opts, ans, {"day": d.day.isoformat()})]
    revenue = d.sold * d.price
    opts, ans = _rupee_options(revenue, [d.bought * d.price, d.sold * (d.price - d.cost), d.sold * d.cost], rng)
    qs.append(Question("sales_money", f"{when} you sold {d.sold} {d.label} at {format_rupees(d.price)} each. "
                       f"How much money came in from {d.label}?", opts, ans, {"day": d.day.isoformat()}))
    start, spent = Decimal("2000"), d.bought * d.cost
    end = start - spent + revenue
    opts, ans = _rupee_options(revenue, [end - start, end, spent], rng)
    qs.append(Question("cash_box", f"You start the day with {format_rupees(start)} in the cash box, take out "
                       f"{format_rupees(spent)} for stock, and end with {format_rupees(end)}. How much did sales bring in?",
                       opts, ans))
    qs.append(_fixed("why_count", "Why is it worth writing the three numbers every day, even on a bad day?",
                     ["A few honest days show patterns you can act on", "Only good days matter",
                      "It is only needed for tax"], 0))
    return qs


BUILDERS = {"margin": margin_questions, "stock": stock_questions, "records": records_questions}


def build_test(skill: str, facts: StallFacts, seed: int) -> list[Question]:
    return BUILDERS[skill](facts, random.Random(seed))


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


def to_json(questions: Sequence[Question]) -> list[dict]:
    return [asdict(q) for q in questions]


# ---- the personalized example ------------------------------------------------------

def example_facts(skill: str, f: StallFacts) -> tuple[str, dict[str, str]]:
    """The fixed-wording example for a lesson, and every number it may contain."""
    a, b = f.main, f.second
    if skill == "margin":
        text = (f"At your stall: {a.label} sells for {format_rupees(a.price)} and costs {format_rupees(a.cost)}, "
                f"so each one earns {format_rupees(a.margin)}.")
        if b.name != a.name:
            text += (f" {b.label} earns {format_rupees(b.margin)} each. On a usual day {a.usual_sold} {a.label} earn "
                     f"{format_rupees(a.usual_sold * a.margin)}, and {b.usual_sold} {b.label} earn "
                     f"{format_rupees(b.usual_sold * b.margin)}.")
        numbers = [a.price, a.cost, a.margin, b.margin, a.usual_sold, b.usual_sold,
                   a.usual_sold * a.margin, b.usual_sold * b.margin]
    elif skill == "stock":
        left = max(a.usual_bought - a.usual_sold, 0)
        text = (f"At your stall: on normal days you usually sell {a.usual_sold} {a.label}, most days between {a.low} "
                f"and {a.high}. You usually buy {a.usual_bought}, so about {left} are left. Each leftover loses "
                f"{format_rupees(a.cost)}; each missed sale loses {format_rupees(a.margin)}.")
        numbers = [a.usual_sold, a.low, a.high, a.usual_bought, left, a.cost, a.margin]
    else:
        d = f.day
        if d is None:
            text, numbers = f"At your stall: write {a.label}'s three numbers at closing every day.", []
        else:
            missing = d.bought - d.sold - d.left
            text = (f"At your stall on {d.day.day} {d.day.strftime('%b')}: you bought {d.bought} {d.label}, sold "
                    f"{d.sold}, and {d.left} were left. That is {d.sold + d.left}, so {missing} are not accounted for.")
            numbers = [d.day.day, d.bought, d.sold, d.left, d.sold + d.left, missing]
    if f.from_sample:
        text = text.replace("At your stall", "At the sample stall", 1)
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


def facts_summary(skill: str, f: StallFacts) -> dict:
    """Plain facts handed to the language model, with numbers as text it should copy exactly."""
    a = f.main
    base = {"item": a.label, "price": format_rupees(a.price), "cost": format_rupees(a.cost),
            "earns_each": format_rupees(a.margin), "usual_sold": a.usual_sold, "sample_stall": f.from_sample}
    if skill == "stock":
        base.update(low=a.low, high=a.high, usual_bought=a.usual_bought,
                    usual_left=max(a.usual_bought - a.usual_sold, 0))
    if skill == "margin" and f.second.name != a.name:
        b = f.second
        base.update(second_item=b.label, second_earns_each=format_rupees(b.margin), second_usual_sold=b.usual_sold,
                    day_earnings_first=format_rupees(a.usual_sold * a.margin),
                    day_earnings_second=format_rupees(b.usual_sold * b.margin))
    if skill == "records" and f.day is not None:
        d = f.day
        base.update(day=f"{d.day.day} {d.day.strftime('%b')}", bought=d.bought, sold=d.sold, left=d.left,
                    not_accounted=d.bought - d.sold - d.left)
    return base

