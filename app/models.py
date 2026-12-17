"""Model interface for turning what the owner says or types into proposed lines.

The real model (hosted Claude, later speech-to-text first) and the stand-in below
share one interface. The stand-in is NOT generative AI and its results are never
presented as product results: it exists so the loop can be built and tested before
the hosted model is connected.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import time
from typing import Protocol, Sequence


@dataclass(frozen=True)
class ProposedLine:
    """One item as the model understood it. ``None`` means the model did not find that figure."""

    item: str
    bought: int | None = None
    sold: int | None = None
    left: int | None = None
    opening: int | None = None
    sold_out_time: time | None = None


@dataclass(frozen=True)
class Extraction:
    lines: tuple[ProposedLine, ...]
    questions: tuple[str, ...] = field(default_factory=tuple)


class ExtractionModel(Protocol):
    """What any model must do: read the owner's text, return proposed lines and questions."""

    name: str

    def extract(self, text: str, item_names: Sequence[str]) -> Extraction: ...


_FIELD = re.compile(r"(bought|sold|left|opening|soldout)\s+(\S+)", re.IGNORECASE)
_NUMBER = re.compile(r"^\d+$")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class StandInModel:
    """A strict, English-only parser for lines such as ``bun bought 20 sold 14 left 6``.

    Each line starts with an item name, followed by ``bought``, ``sold``, ``left``,
    optionally ``opening`` and ``soldout HH:MM``. Anything it cannot read becomes a question
    for the owner. It never guesses a number.
    """

    name = "stand-in-v1 (rule-based, not generative AI)"

    def extract(self, text: str, item_names: Sequence[str]) -> Extraction:
        known = set(item_names)
        lines: list[ProposedLine] = []
        questions: list[str] = []
        for raw in re.split(r"[\n;]+", text):
            raw = raw.strip()
            if not raw:
                continue
            parts = raw.split(None, 1)
            item = parts[0].lower()
            if item not in known:
                questions.append(f"'{parts[0]}' is not an item on this stall. Did you mean one of: {', '.join(sorted(known))}?")
                continue
            body = parts[1] if len(parts) > 1 else ""
            found: dict[str, str] = {}
            for key, value in _FIELD.findall(body):
                found[key.lower()] = value
            unknown_words = _FIELD.sub("", body).split()
            if unknown_words:
                questions.append(f"{item}: I did not understand '{' '.join(unknown_words)}'. Please write it as: {item} bought N sold N left N.")
            line = _to_line(item, found, questions)
            lines.append(line)
        return Extraction(tuple(lines), tuple(questions))


def _to_line(item: str, found: dict[str, str], questions: list[str]) -> ProposedLine:
    values: dict[str, int | None] = {}
    for key in ("bought", "sold", "left", "opening"):
        raw = found.get(key)
        if raw is None:
            # opening is optional here: the checker fills it from yesterday or asks
            values[key] = None
            if key != "opening":
                questions.append(f"{item}: how many {key}? (for example: {item} {key} 10)")
            continue
        if not _NUMBER.match(raw):
            questions.append(f"{item}: '{raw}' is not a whole number for {key}.")
            values[key] = None
            continue
        values[key] = int(raw)
    sold_out: time | None = None
    if "soldout" in found:
        if _TIME.match(found["soldout"]):
            sold_out = time.fromisoformat(found["soldout"])
        else:
            questions.append(f"{item}: sold-out time should look like 18:30, not '{found['soldout']}'.")
    return ProposedLine(
        item=item,
        bought=values["bought"],
        sold=values["sold"],
        left=values["left"],
        opening=values["opening"],
        sold_out_time=sold_out,
    )
