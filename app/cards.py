"""Advice cards in fixed wording ("template-v1").

The card is built only from a finding's calculated figures. Every number it shows is
recorded in ``Card.quoted``, and tests check that the text contains no other number.
When the language model writes cards later, the same check becomes the number checker.

English only for now. Hindi wording needs a reviewer before it is added.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Mapping, Sequence

from app.calc import format_rupees
from app.forecast import MIN_DAYS
from app.recommend import PurchaseFinding, pick_one

TEMPLATE = "template-v1"
DAY_WORDS = {"normal": "normal", "market": "market", "holiday": "holiday"}
_NUMBER = re.compile(r"₹\d+(?:,\d+)*(?:\.\d+)?|\d+(?:\.\d+)?")


@dataclass(frozen=True)
class Card:
    kind: str  # buy_less | try_more | keep_recording | nothing_to_change
    item: str | None
    headline: str
    lines: tuple[str, ...]
    note: str
    current_qty: int | None
    suggested_qty: int | None
    quoted: Mapping[str, str]
    template: str = TEMPLATE

    @property
    def actionable(self) -> bool:
        return self.kind in ("buy_less", "try_more")

    @property
    def text(self) -> str:
        return "\n".join((self.headline, *self.lines, self.note))


def whole(value: Decimal | int) -> int:
    """Round half up to a whole number, for 'about' figures."""
    return int(Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def about_rupees(value: Decimal) -> str:
    return format_rupees(Decimal(whole(value)))


def numbers_in(text: str) -> list[str]:
    """Every number as written in the text, rupee amounts kept whole."""
    return _NUMBER.findall(text)


def unquoted_numbers(card: Card) -> list[str]:
    """Numbers in the card's text that are not among its quoted figures. Should be empty."""
    allowed = set(card.quoted.values())
    return [n for n in numbers_in(card.text) if n not in allowed]


def _note(f: PurchaseFinding, q: dict[str, str]) -> str:
    q["days_used"] = str(f.days_used)
    parts = [f"Based on {q['days_used']} {DAY_WORDS[f.day_type]} days you recorded."]
    if f.estimated:
        parts.append("The cost is your own estimate.")
    if f.ran_out_days and f.kind == "buy_less":
        q["ran_out_days"] = str(f.ran_out_days)
        parts.append(f"It ran out on {q['ran_out_days']} of them, so real demand may be a little higher.")
    return " ".join(parts)


def _buy_less(f: PurchaseFinding, label: str) -> Card:
    assert f.demand is not None and f.avg_leftover is not None and f.avg_leftover_cost is not None
    q = {
        "current_qty": str(f.current_qty),
        "suggested_qty": str(f.suggested_qty),
        "days_used": str(f.days_used),
        "avg_leftover": str(whole(f.avg_leftover)),
        "avg_leftover_cost": about_rupees(f.avg_leftover_cost),
        "unit_cost": format_rupees(f.unit_cost),
        "unit_margin": format_rupees(f.unit_margin),
        "replay_suggested": about_rupees(f.replay_suggested),
        "replay_now": about_rupees(f.replay_now),
        "demand_typical": str(f.demand.typical),
        "demand_low": str(f.demand.low),
        "demand_high": str(f.demand.high),
    }
    day = DAY_WORDS[f.day_type]
    lines = (
        f"On your last {q['days_used']} {day} days you bought {q['current_qty']}. "
        f"About {q['avg_leftover']} were left over each day: about {q['avg_leftover_cost']} thrown away every day.",
        f"Each one left over loses {q['unit_cost']}. Each one you could not sell loses {q['unit_margin']}. "
        "So buying a little less than you usually sell costs you less.",
        f"If you had bought {q['suggested_qty']} every day, it would have earned about {q['replay_suggested']} "
        f"a day instead of about {q['replay_now']}.",
        f"You usually sell {q['demand_typical']}, most days between {q['demand_low']} and {q['demand_high']}. "
        "If you expect a busy day, buy more.",
    )
    note = _note(f, q)
    return Card(
        "buy_less", f.item, f"{label}: buy {q['suggested_qty']} tomorrow, not {q['current_qty']}",
        lines, note, f.current_qty, f.suggested_qty, q,
    )


def _try_more(f: PurchaseFinding, label: str) -> Card:
    assert f.trial_worst_case is not None and f.trial_best_case is not None
    step = f.suggested_qty - f.current_qty
    q = {
        "current_qty": str(f.current_qty),
        "suggested_qty": str(f.suggested_qty),
        "ran_out_days": str(f.ran_out_days),
        "days_used": str(f.days_used),
        "step": str(step),
        "trial_worst_case": format_rupees(f.trial_worst_case),
        "trial_best_case": format_rupees(f.trial_best_case),
    }
    day = DAY_WORDS[f.day_type]
    extra = "one extra" if step == 1 else f"{q['step']} extra"
    lines = (
        f"It ran out on {q['ran_out_days']} of your last {q['days_used']} {day} days. "
        "Some customers may have gone without.",
        "When it runs out, your records cannot show how many more people wanted it. "
        f"Buying {extra} for a few days will show you.",
        f"If the extra does not sell, you lose {q['trial_worst_case']}. If it sells, you earn {q['trial_best_case']} more.",
    )
    return Card(
        "try_more", f.item, f"{label}: try {q['suggested_qty']} tomorrow instead of {q['current_qty']}",
        lines, _note(f, q), f.current_qty, f.suggested_qty, q,
    )


def make_card(findings: Sequence[PurchaseFinding], labels: Mapping[str, str], day_type: str = "normal") -> Card:
    """The one card for tomorrow, or a plain message when there is nothing to act on."""
    best = pick_one(findings)
    if best is not None:
        label = labels.get(best.item, best.item)
        return _buy_less(best, label) if best.kind == "buy_less" else _try_more(best, label)

    waiting = [f for f in findings if f.kind == "need_more_days"]
    if waiting:
        have = max(f.days_used for f in waiting)
        q = {"min_days": str(MIN_DAYS), "days_used": str(have)}
        day = DAY_WORDS[day_type]
        return Card(
            "keep_recording", None, "Keep recording your sales",
            (f"After {q['min_days']} {day} days I can suggest how many to buy. "
             f"You have recorded {q['days_used']} so far.",),
            "", None, None, q,
        )
    return Card(
        "nothing_to_change", None, "Nothing to change tomorrow",
        ("Your buying looks close to right for the items I can check.",),
        "", None, None, {},
    )
