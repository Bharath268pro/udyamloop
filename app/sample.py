"""Load the invented sample diary used for demos and tests.

The diary is clearly invented history. It is never presented as real results.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from app.calc import EntryError, ItemDay, check_item_day
from app.forecast import DayRecord

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "sample_diary.json"
DAY_TYPES = frozenset({"normal", "market", "holiday"})


class DiaryError(ValueError):
    """Raised when the diary file is malformed or inconsistent."""


@dataclass(frozen=True)
class SampleItem:
    name: str
    label_hi: str
    label_en: str
    unit_cost: Decimal
    price: Decimal
    perishable: bool
    cost_estimated: bool
    made_once_a_day: bool


@dataclass(frozen=True)
class SampleLine:
    item: str
    bought: int
    sold: int
    left: int
    opening: int = 0
    sold_out_time: time | None = None


@dataclass(frozen=True)
class SampleDay:
    day: date
    day_type: str
    lines: tuple[SampleLine, ...]


@dataclass(frozen=True)
class SampleDiary:
    business_name: str
    language: str
    items: tuple[SampleItem, ...]
    days: tuple[SampleDay, ...]

    def item(self, name: str) -> SampleItem:
        for it in self.items:
            if it.name == name:
                return it
        raise KeyError(name)

    def item_days(self, day: SampleDay) -> list[ItemDay]:
        """Turn one diary day into calculation inputs."""
        out = []
        for line in day.lines:
            it = self.item(line.item)
            out.append(
                ItemDay(
                    item=it.name,
                    unit_cost=it.unit_cost,
                    price=it.price,
                    bought=line.bought,
                    sold=line.sold,
                    left=line.left,
                    opening=line.opening,
                    perishable=it.perishable,
                    cost_estimated=it.cost_estimated,
                    sold_out=line.sold_out_time is not None,
                    made_once_a_day=it.made_once_a_day,
                )
            )
        return out

    def day_records(self) -> list[DayRecord]:
        """The whole diary as calculation-ready days."""
        return [DayRecord(d.day, d.day_type, tuple(self.item_days(d))) for d in self.days]


def _money(raw: Any, where: str) -> Decimal:
    if not isinstance(raw, str):
        raise DiaryError(f"{where}: money must be a string such as \"4.50\", got {raw!r}")
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise DiaryError(f"{where}: not a number: {raw!r}") from exc
    if value != value.quantize(Decimal("0.01")):
        raise DiaryError(f"{where}: more precise than a paisa: {raw!r}")
    return value


def _count(raw: Any, where: str) -> int:
    if not isinstance(raw, int) or isinstance(raw, bool):
        raise DiaryError(f"{where}: must be a whole number, got {raw!r}")
    return raw


def parse_diary(data: dict[str, Any]) -> SampleDiary:
    """Validate a diary dictionary and convert it to typed records."""
    if data.get("invented") is not True:
        raise DiaryError("sample diary must be marked \"invented\": true")
    try:
        items = tuple(
            SampleItem(
                name=i["name"],
                label_hi=i["label_hi"],
                label_en=i["label_en"],
                unit_cost=_money(i["unit_cost"], f"item {i['name']} unit_cost"),
                price=_money(i["price"], f"item {i['name']} price"),
                perishable=bool(i["perishable"]),
                cost_estimated=bool(i["cost_estimated"]),
                made_once_a_day=bool(i["made_once_a_day"]),
            )
            for i in data["items"]
        )
        names = {i.name for i in items}
        if len(names) != len(items):
            raise DiaryError("duplicate item names")

        days = []
        for d in data["days"]:
            where = f"day {d['date']}"
            if d["day_type"] not in DAY_TYPES:
                raise DiaryError(f"{where}: unknown day_type {d['day_type']!r}")
            lines = []
            for ln in d["lines"]:
                if ln["item"] not in names:
                    raise DiaryError(f"{where}: unknown item {ln['item']!r}")
                lw = f"{where} {ln['item']}"
                t = ln.get("sold_out_time")
                lines.append(
                    SampleLine(
                        item=ln["item"],
                        bought=_count(ln["bought"], f"{lw} bought"),
                        sold=_count(ln["sold"], f"{lw} sold"),
                        left=_count(ln["left"], f"{lw} left"),
                        opening=_count(ln.get("opening", 0), f"{lw} opening"),
                        sold_out_time=time.fromisoformat(t) if t else None,
                    )
                )
            days.append(SampleDay(date.fromisoformat(d["date"]), d["day_type"], tuple(lines)))
    except KeyError as exc:
        raise DiaryError(f"missing field {exc}") from exc

    diary = SampleDiary(
        business_name=data["business"]["name"],
        language=data["business"]["language"],
        items=items,
        days=tuple(sorted(days, key=lambda x: x.day)),
    )
    _check_consistency(diary)
    return diary


def _check_consistency(diary: SampleDiary) -> None:
    seen: set[date] = set()
    carried: dict[str, int] = {}
    for day in diary.days:
        if day.day in seen:
            raise DiaryError(f"day {day.day} appears twice")
        seen.add(day.day)
        for d in diary.item_days(day):
            try:
                check_item_day(d)
            except EntryError as exc:
                raise DiaryError(f"day {day.day}: {exc}") from exc
            if not d.perishable:
                expected = carried.get(d.item, 0)
                if d.opening != expected:
                    raise DiaryError(
                        f"day {day.day} {d.item}: opening {d.opening} but {expected} left the day before"
                    )
                carried[d.item] = d.left
            elif d.opening:
                raise DiaryError(f"day {day.day} {d.item}: perishable items cannot carry stock")


def load_diary(path: Path = DEFAULT_PATH) -> SampleDiary:
    with path.open(encoding="utf-8") as f:
        return parse_diary(json.load(f))
