"""Today's market: wholesale prices of common materials, and the dollar rate.

Two public sources, read by the server at most once every few hours and saved, so pages
stay fast and an outage shows the last saved figures with their real date:

- Agmarknet (Government of India): average mandi prices across India. This is the public
  view its own website loads; it is not a documented service, so it may change.
- European Central Bank reference rates, through frankfurter.dev: rupees for one US dollar.

Nothing about the owner is sent. If nothing could be read, the page says so and shows no
figures. Prices are never estimated.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Mapping

from sqlmodel import Session, select

from app.records import MarketSnapshot

log = logging.getLogger(__name__)

AGMARKNET = "https://api.agmarknet.gov.in/v1/dashboard-default-data/?dashboard=marketwise_price_arrival&date={day}"
DOLLAR = "https://api.frankfurter.dev/v1/{start}..?base=USD&symbols=INR"
FRESH_FOR = timedelta(hours=6)
RETRY_AFTER = 15 * 60  # seconds between attempts when a source fails
TIMEOUT, MAX_BYTES = 6, 2_000_000
NOTABLE = Decimal("5")  # percent; smaller daily moves are ordinary

# Agmarknet's name -> [English, Hindi]
MATERIALS = {
    "Wheat": ["Wheat", "गेहूँ"], "Maize": ["Maize", "मक्का"], "Bajra(Pearl Millet/Cumbu)": ["Bajra", "बाजरा"],
    "Ragi(Finger Millet)": ["Ragi", "रागी"], "Bengal Gram(Gram)(Whole)": ["Chana", "चना"],
    "Black Gram(Urd Beans)(Whole)": ["Urad", "उड़द"], "Green Gram(Moong)(Whole)": ["Moong", "मूँग"],
    "Mustard": ["Mustard seed", "सरसों"], "Groundnut": ["Groundnut", "मूँगफली"],
    "Sesamum(Sesame,Gingelly,Til)": ["Sesame (til)", "तिल"], "Onion": ["Onion", "प्याज़"], "Potato": ["Potato", "आलू"],
    "Tomato": ["Tomato", "टमाटर"], "Cotton": ["Cotton", "कपास"], "Jute": ["Jute", "जूट"],
}
FOR_KIND = {
    "meals": ["Onion", "Potato", "Tomato", "Wheat", "Mustard"],
    "sweets": ["Wheat", "Bengal Gram(Gram)(Whole)", "Groundnut", "Sesamum(Sesame,Gingelly,Til)"],
    "preserves": ["Mustard", "Black Gram(Urd Beans)(Whole)", "Tomato", "Groundnut"],
    "spices": ["Mustard", "Wheat", "Bajra(Pearl Millet/Cumbu)", "Ragi(Finger Millet)", "Bengal Gram(Gram)(Whole)"],
}
FOR_SECTOR = {"food": ["Wheat", "Onion", "Potato", "Tomato"], "textile": ["Cotton", "Jute"]}

Fetch = Callable[[str], Any]


def fetch_json(url: str) -> Any:
    """Read one public address. No cookies and nothing that identifies the app or the owner."""
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        body = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("answer too large")
    return json.loads(body)


def _amount(raw: Any) -> str | None:
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        return None
    return str(value) if value.is_finite() and 0 < value < 10_000_000 else None


def read_prices(answer: Mapping[str, Any]) -> dict:
    """{"day": ISO date, "prices": {name: {"now", "before"}}} from Agmarknet. Rupees a quintal (100 kg)."""
    prices, day = {}, None
    for row in answer["data"]["records"]:
        now = _amount(row.get("as_on_price"))
        if row.get("cmdt_name") in MATERIALS and now:
            day = datetime.strptime(row["reported_date"], "%d-%m-%Y").date()
            prices[row["cmdt_name"]] = {"now": now, "before": _amount(row.get("one_day_ago_price"))}
    if not prices or day is None:
        raise ValueError("no prices in the answer")
    return {"day": day.isoformat(), "prices": prices}


def read_dollar(answer: Mapping[str, Any]) -> dict:
    days = sorted((date.fromisoformat(d), _amount(r.get("INR"))) for d, r in answer["rates"].items())
    days = [(d, r) for d, r in days if r]
    if not days:
        raise ValueError("no rate in the answer")
    return {"day": days[-1][0].isoformat(), "now": days[-1][1], "before": days[0][1], "since": days[0][0].isoformat()}


class Market:
    """Keeps the saved figures up to date. One per running app."""

    def __init__(self, fetch: Fetch | None) -> None:
        self.fetch = fetch  # None: never go online
        self._lock = threading.Lock()
        self._tried: dict[str, float] = {}

    def _refresh(self, source: str, today: date) -> dict | None:
        try:
            if source == "prices":
                return read_prices(self.fetch(AGMARKNET.format(day=today.isoformat())))
            return read_dollar(self.fetch(DOLLAR.format(start=(today - timedelta(days=8)).isoformat())))
        except Exception as exc:  # offline, changed format, timeout: the library must still open
            log.warning("market source %s failed: %s", source, exc)
            return None

    def latest(self, session: Session, today: date, now: datetime | None = None) -> dict[str, dict]:
        """The newest saved figures by source, refreshing first when they are old."""
        now = now or datetime.now(timezone.utc)
        rows = {r.source: r for r in session.exec(select(MarketSnapshot)).all()}
        if self.fetch is not None and self._lock.acquire(blocking=False):  # one visitor refreshes, others see the saved
            try:
                due = [s for s in ("prices", "dollar") if self._is_due(rows.get(s), s, now)]
                for s in due:
                    self._tried[s] = time.monotonic()
                with ThreadPoolExecutor(2) as pool:
                    for s, data in zip(due, pool.map(lambda s: self._refresh(s, today), due)):
                        if data is not None:
                            row = rows.setdefault(s, MarketSnapshot(source=s, data_json="", fetched_at=now))
                            row.data_json, row.fetched_at = json.dumps(data), now
                            session.add(row)
                session.commit()
            finally:
                self._lock.release()
        return {s: json.loads(r.data_json) for s, r in rows.items()}

    def _is_due(self, row: MarketSnapshot | None, source: str, now: datetime) -> bool:
        if source in self._tried and time.monotonic() - self._tried[source] < RETRY_AFTER:
            return False
        if row is None:
            return True
        at = row.fetched_at if row.fetched_at.tzinfo else row.fetched_at.replace(tzinfo=timezone.utc)
        return now - at > FRESH_FOR


@dataclass(frozen=True)
class Line:
    name: str
    per_kg: Decimal
    change: Decimal | None  # percent against the market day before
    notable: bool


def change(now: str, before: str | None) -> Decimal | None:
    if not before:
        return None
    return ((Decimal(now) - Decimal(before)) / Decimal(before) * 100).quantize(Decimal("0.1"))


def view(data: Mapping[str, dict], kind: str, sector: str, language: str) -> dict:
    """What one owner sees: the materials that matter to her kind of business, and the dollar."""
    at = 1 if language == "hi" else 0
    prices = data.get("prices")
    lines = []
    for name in FOR_KIND.get(kind, FOR_SECTOR[sector]):
        row = prices["prices"].get(name) if prices else None
        if row:
            moved = change(row["now"], row["before"])
            lines.append(Line(MATERIALS[name][at], Decimal(row["now"]) / 100, moved,
                              moved is not None and abs(moved) >= NOTABLE))
    dollar = data.get("dollar")
    return {
        "lines": lines, "day": date.fromisoformat(prices["day"]) if prices else None,
        "notable": max((x for x in lines if x.notable), key=lambda x: abs(x.change), default=None),
        "dollar": dollar and {"rate": Decimal(dollar["now"]), "day": date.fromisoformat(dollar["day"]),
                              "since": date.fromisoformat(dollar["since"]), "change": change(dollar["now"], dollar["before"])},
    }
