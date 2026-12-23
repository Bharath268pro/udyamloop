"""From proposed lines to a confirmed day.

Flow: owner's text -> model proposes lines -> ``check_proposal`` turns them into exact
counts or questions -> ``readback`` states the figures back in plain words -> the owner
confirms -> ``confirm_day`` saves. Nothing is written before the owner confirms.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Sequence

from sqlmodel import Session

from app.calc import EntryError, check_item_day
from app.models import Extraction, ExtractionModel, ProposedLine
from app.records import (
    DayEntry, Item, LineInput, closing_before, item_day_for, items_by_name, replace_day, save_day,
)


DAY_TYPE_WORDS = {"normal": "normal day", "market": "market day", "holiday": "holiday"}


@dataclass(frozen=True)
class CheckedDay:
    """A proposal that passed every check and is ready to read back."""

    business_id: int
    day: date
    day_type: str
    lines: tuple[LineInput, ...]
    labels: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Checked:
    """Either a ready day, or the questions the owner still has to answer."""

    day: CheckedDay | None
    questions: tuple[str, ...]

    @property
    def ready(self) -> bool:
        return self.day is not None


def _missing(line: ProposedLine) -> list[str]:
    out = []
    for name in ("bought", "sold", "left"):
        if getattr(line, name) is None:
            out.append(name)
    return out


def check_proposal(
    session: Session, business_id: int, day: date, extraction: Extraction, *, day_type: str = "normal"
) -> Checked:
    """Check every proposed line against the business's items and the arithmetic rules.

    Returns questions instead of raising, so the owner can correct the entry. Opening stock
    for items that keep comes from the last saved day; spoiling items open at zero.
    """
    if day_type not in DAY_TYPE_WORDS:
        return Checked(None, (f"'{day_type}' is not a day type. Use normal, market or holiday.",))
    items: dict[str, Item] = items_by_name(session, business_id)
    questions = list(extraction.questions)
    ready: list[LineInput] = []
    seen: set[str] = set()

    for line in extraction.lines:
        if line.item not in items:
            questions.append(f"'{line.item}' is not an item on this stall.")
            continue
        if not items[line.item].active:
            questions.append(f"{line.item} is retired. Restore it on the Products page to record it.")
            continue
        if line.item in seen:
            questions.append(f"{line.item} is written twice. Keep one line for it.")
            continue
        seen.add(line.item)
        gaps = _missing(line)
        if gaps:
            if not any(q.startswith(f"{line.item}:") for q in extraction.questions):
                questions.append(f"{line.item}: {', '.join(gaps)} is missing.")
            continue
        opening = line.opening
        if opening is None:
            it = items[line.item]
            if it.perishable:
                opening = 0
            else:
                carried = closing_before(session, business_id, it.id, day)
                if carried is None:
                    questions.append(f"{line.item}: how many were there at the start of the day? (for example: {line.item} opening 10)")
                    continue
                opening = carried
        candidate = LineInput(
            item=line.item,
            bought=line.bought,
            sold=line.sold,
            left=line.left,
            opening=opening,
            sold_out_time=line.sold_out_time,
        )
        try:
            _arithmetic_check(items[line.item], candidate)
        except EntryError as exc:
            questions.append(str(exc))
            continue
        ready.append(candidate)

    if questions or not ready:
        if not ready and not questions:
            questions.append("I did not find any item in what you said.")
        return Checked(None, tuple(questions))

    labels = {name: items[name].label_en or name for name in seen}
    return Checked(CheckedDay(business_id, day, day_type, tuple(ready), labels), ())


def _arithmetic_check(item: Item, line: LineInput) -> None:
    """Same rules the calculation module enforces, reported as a plain question."""
    check_item_day(item_day_for(item, line.opening, line.bought, line.sold, line.left, line.sold_out_time))


def readback(checked: CheckedDay) -> str:
    """The figures in plain words, ending with the question the owner answers."""
    lines = []
    for ln in checked.lines:
        label = checked.labels.get(ln.item, ln.item)
        parts = []
        if ln.opening:
            parts.append(f"{ln.opening} from yesterday")
        parts.append(f"bought {ln.bought}")
        parts.append(f"sold {ln.sold}")
        parts.append(f"left {ln.left}")
        if ln.sold_out_time is not None:
            parts.append(f"sold out at {ln.sold_out_time.strftime('%H:%M')}")
        lines.append(f"{label}: " + ", ".join(parts))
    kind = DAY_TYPE_WORDS[checked.day_type]
    return f"Day {checked.day.isoformat()} ({kind}):\n" + "\n".join(lines) + "\nIs this right? Reply yes, or tell me what to change."


def confirm_day(session: Session, checked: CheckedDay, *, source: str = "typed") -> DayEntry:
    """Save a day the owner has confirmed. Called only after an explicit yes."""
    entry = save_day(
        session, checked.business_id, checked.day, list(checked.lines), day_type=checked.day_type, source=source
    )
    session.commit()
    return entry


def correct_day(session: Session, checked: CheckedDay, *, source: str = "typed") -> DayEntry:
    """Replace a saved day after the owner confirmed the corrected read-back."""
    entry = replace_day(
        session, checked.business_id, checked.day, list(checked.lines), day_type=checked.day_type, source=source
    )
    session.commit()
    return entry


def run_entry(
    session: Session,
    model: ExtractionModel,
    business_id: int,
    day: date,
    text: str,
    *,
    day_type: str = "normal",
) -> tuple[Checked, str | None]:
    """Full proposal step: model, checks, and the read-back text if ready. Saves nothing.

    ``day_type`` is the owner's answer to "normal day or market day?", never a model guess.
    """
    names = sorted(items_by_name(session, business_id))
    extraction = model.extract(text, names)
    checked = check_proposal(session, business_id, day, extraction, day_type=day_type)
    if checked.day is None:
        return checked, None
    return checked, readback(checked.day)
