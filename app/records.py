"""Database tables and queries for the Business Twin (first cut).

Money is stored as whole paise so SQLite never rounds it. Each day's line keeps a
copy of the cost and price used that day, so later price changes do not rewrite history.
Only confirmed entries are saved: the owner has heard the read-back and agreed.

Each card the owner answers is stored with the exact text and figures shown, and the
choice made. Outcome and skill-evidence tables come later.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import Iterable, Mapping

from sqlalchemy import CheckConstraint, UniqueConstraint, event
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Field, Session, SQLModel, create_engine, select

from app.calc import ItemDay, check_item_day
from app.forecast import DayRecord
from app.sample import SampleDiary

PAISE_PER_RUPEE = 100
DAY_TYPES = ("normal", "market", "holiday")
SOURCES = ("typed", "voice", "sample")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Business(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    language: str = "hi"
    is_sample: bool = False
    created_at: datetime = Field(default_factory=_utcnow)


class Item(SQLModel, table=True):
    __table_args__ = (
        UniqueConstraint("business_id", "name"),
        CheckConstraint("unit_cost_paise >= 0 AND price_paise >= 0", name="item_money_not_negative"),
    )

    id: int | None = Field(default=None, primary_key=True)
    business_id: int = Field(foreign_key="business.id", index=True)
    name: str
    label_hi: str = ""
    label_en: str = ""
    unit_cost_paise: int
    price_paise: int
    perishable: bool = True
    cost_estimated: bool = False
    made_once_a_day: bool = True
    active: bool = True


class DayEntry(SQLModel, table=True):
    __table_args__ = (
        UniqueConstraint("business_id", "day"),
        CheckConstraint(f"day_type IN {DAY_TYPES}", name="day_type_known"),
        CheckConstraint(f"source IN {SOURCES}", name="source_known"),
    )

    id: int | None = Field(default=None, primary_key=True)
    business_id: int = Field(foreign_key="business.id", index=True)
    day: date
    day_type: str = "normal"
    source: str = "typed"
    confirmed_at: datetime = Field(default_factory=_utcnow)


class ItemLine(SQLModel, table=True):
    __table_args__ = (
        UniqueConstraint("entry_id", "item_id"),
        CheckConstraint(
            "opening >= 0 AND bought >= 0 AND sold >= 0 AND \"left\" >= 0", name="counts_not_negative"
        ),
        CheckConstraint("sold + \"left\" <= opening + bought", name="no_overselling"),
    )

    id: int | None = Field(default=None, primary_key=True)
    entry_id: int = Field(foreign_key="dayentry.id", index=True)
    item_id: int = Field(foreign_key="item.id", index=True)
    opening: int = 0
    bought: int
    sold: int
    left: int
    sold_out_time: time | None = None
    unit_cost_paise: int
    price_paise: int


DECISIONS = ("accept", "change", "postpone", "reject")


class Recommendation(SQLModel, table=True):
    """A card exactly as the owner saw it. One per business per day it is for."""

    __table_args__ = (UniqueConstraint("business_id", "for_day"),)

    id: int | None = Field(default=None, primary_key=True)
    business_id: int = Field(foreign_key="business.id", index=True)
    for_day: date
    day_type: str
    item: str
    kind: str
    current_qty: int | None = None
    suggested_qty: int | None = None
    card_text: str
    figures_json: str
    template: str
    created_at: datetime = Field(default_factory=_utcnow)


class Choice(SQLModel, table=True):
    __table_args__ = (
        CheckConstraint(f"decision IN {DECISIONS}", name="decision_known"),
        CheckConstraint("chosen_qty IS NULL OR chosen_qty >= 0", name="chosen_qty_not_negative"),
    )

    id: int | None = Field(default=None, primary_key=True)
    recommendation_id: int = Field(foreign_key="recommendation.id", unique=True)
    decision: str
    chosen_qty: int | None = None
    reason: str = ""
    decided_at: datetime = Field(default_factory=_utcnow)


class Correction(SQLModel, table=True):
    """A saved day the owner corrected: the old figures are kept, so nothing is silently rewritten."""

    id: int | None = Field(default=None, primary_key=True)
    business_id: int = Field(foreign_key="business.id", index=True)
    day: date
    old_day_type: str
    old_lines_json: str
    corrected_at: datetime = Field(default_factory=_utcnow)


@dataclass(frozen=True)
class LineInput:
    """One item's confirmed figures for a day, before saving."""

    item: str
    bought: int
    sold: int
    left: int
    opening: int = 0
    sold_out_time: time | None = None


def rupees_to_paise(amount: Decimal) -> int:
    """Convert exact rupees to paise; refuse anything finer than a paisa."""
    paise = amount * PAISE_PER_RUPEE
    if paise != paise.to_integral_value():
        raise ValueError(f"{amount} rupees is not a whole number of paise")
    return int(paise)


def paise_to_rupees(paise: int) -> Decimal:
    return Decimal(paise) / PAISE_PER_RUPEE


def make_engine(url: str = "sqlite://") -> Engine:
    """Create an engine; for SQLite, switch on foreign-key checks."""
    kwargs: dict = {}
    if url.startswith("sqlite"):
        # the web server answers requests on several threads
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            kwargs["poolclass"] = StaticPool  # one shared in-memory database
    engine = create_engine(url, **kwargs)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_connection, _record) -> None:  # pragma: no cover - driver hook
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    SQLModel.metadata.create_all(engine)
    return engine


def items_by_name(session: Session, business_id: int) -> dict[str, Item]:
    rows = session.exec(select(Item).where(Item.business_id == business_id)).all()
    return {it.name: it for it in rows}


def save_day(
    session: Session,
    business_id: int,
    day: date,
    lines: Iterable[LineInput],
    *,
    day_type: str = "normal",
    source: str = "typed",
) -> DayEntry:
    """Validate and save one confirmed day. Raises ``EntryError`` or ``KeyError`` before writing anything."""
    items = items_by_name(session, business_id)
    lines = list(lines)
    if len({ln.item for ln in lines}) != len(lines):
        raise ValueError("an item appears twice in the same day")
    for ln in lines:
        it = items[ln.item]  # KeyError for unknown items
        check_item_day(item_day_for(it, ln.opening, ln.bought, ln.sold, ln.left, ln.sold_out_time))

    entry = DayEntry(business_id=business_id, day=day, day_type=day_type, source=source)
    session.add(entry)
    session.flush()
    for ln in lines:
        it = items[ln.item]
        session.add(
            ItemLine(
                entry_id=entry.id,
                item_id=it.id,
                opening=ln.opening,
                bought=ln.bought,
                sold=ln.sold,
                left=ln.left,
                sold_out_time=ln.sold_out_time,
                unit_cost_paise=it.unit_cost_paise,
                price_paise=it.price_paise,
            )
        )
    session.flush()
    return entry


def item_day_for(
    it: Item,
    opening: int,
    bought: int,
    sold: int,
    left: int,
    sold_out_time: time | None,
    unit_cost_paise: int | None = None,
    price_paise: int | None = None,
) -> ItemDay:
    return ItemDay(
        item=it.name,
        unit_cost=paise_to_rupees(it.unit_cost_paise if unit_cost_paise is None else unit_cost_paise),
        price=paise_to_rupees(it.price_paise if price_paise is None else price_paise),
        bought=bought,
        sold=sold,
        left=left,
        opening=opening,
        perishable=it.perishable,
        cost_estimated=it.cost_estimated,
        sold_out=sold_out_time is not None,
        made_once_a_day=it.made_once_a_day,
    )


def item_days_for_entry(session: Session, entry_id: int) -> list[ItemDay]:
    """Calculation inputs for a saved day, using the prices recorded that day."""
    rows = session.exec(
        select(ItemLine, Item).where(ItemLine.entry_id == entry_id).where(ItemLine.item_id == Item.id)
    ).all()
    return [
        item_day_for(it, ln.opening, ln.bought, ln.sold, ln.left, ln.sold_out_time, ln.unit_cost_paise, ln.price_paise)
        for ln, it in rows
    ]


def closing_before(session: Session, business_id: int, item_id: int, day: date) -> int | None:
    """What was left of an item at closing on the most recent saved day before ``day``."""
    row = session.exec(
        select(ItemLine.left)
        .where(ItemLine.item_id == item_id)
        .where(ItemLine.entry_id == DayEntry.id)
        .where(DayEntry.business_id == business_id)
        .where(DayEntry.day < day)
        .order_by(DayEntry.day.desc())
        .limit(1)
    ).first()
    return None if row is None else int(row)


def entries(session: Session, business_id: int) -> list[DayEntry]:
    return list(
        session.exec(select(DayEntry).where(DayEntry.business_id == business_id).order_by(DayEntry.day)).all()
    )


def day_records(session: Session, business_id: int) -> list[DayRecord]:
    """All confirmed days for a business, oldest first, ready for forecasting."""
    return [
        DayRecord(e.day, e.day_type, tuple(item_days_for_entry(session, e.id)))
        for e in entries(session, business_id)
    ]


def seed_sample(session: Session, diary: SampleDiary) -> int:
    """Create the invented sample business with its history. Returns the business id."""
    biz = Business(name=diary.business_name, language=diary.language, is_sample=True)
    session.add(biz)
    session.flush()
    for it in diary.items:
        session.add(
            Item(
                business_id=biz.id,
                name=it.name,
                label_hi=it.label_hi,
                label_en=it.label_en,
                unit_cost_paise=rupees_to_paise(it.unit_cost),
                price_paise=rupees_to_paise(it.price),
                perishable=it.perishable,
                cost_estimated=it.cost_estimated,
                made_once_a_day=it.made_once_a_day,
            )
        )
    session.flush()
    for d in diary.days:
        save_day(
            session,
            biz.id,
            d.day,
            [LineInput(ln.item, ln.bought, ln.sold, ln.left, ln.opening, ln.sold_out_time) for ln in d.lines],
            day_type=d.day_type,
            source="sample",
        )
    return biz.id


def record_choice(
    session: Session,
    business_id: int,
    *,
    for_day: date,
    day_type: str,
    item: str,
    kind: str,
    current_qty: int | None,
    suggested_qty: int | None,
    card_text: str,
    figures: Mapping[str, object],
    template: str,
    decision: str,
    chosen_qty: int | None = None,
    reason: str = "",
) -> Choice:
    """Store the card shown and the owner's answer together. Raises ``ValueError`` for a bad answer."""
    if decision not in DECISIONS:
        raise ValueError(f"unknown decision {decision!r}")
    if decision == "change":
        if chosen_qty is None or chosen_qty < 0:
            raise ValueError("a changed plan needs a number of 0 or more")
    elif decision == "accept":
        chosen_qty = suggested_qty
    else:
        chosen_qty = None
    rec = Recommendation(
        business_id=business_id,
        for_day=for_day,
        day_type=day_type,
        item=item,
        kind=kind,
        current_qty=current_qty,
        suggested_qty=suggested_qty,
        card_text=card_text,
        figures_json=json.dumps({k: str(v) for k, v in figures.items()}, sort_keys=True),
        template=template,
    )
    session.add(rec)
    session.flush()
    choice = Choice(recommendation_id=rec.id, decision=decision, chosen_qty=chosen_qty, reason=reason.strip()[:500])
    session.add(choice)
    session.commit()
    return choice


def choice_for_day(session: Session, business_id: int, for_day: date) -> tuple[Recommendation, Choice] | None:
    row = session.exec(
        select(Recommendation, Choice)
        .where(Recommendation.business_id == business_id)
        .where(Recommendation.for_day == for_day)
        .where(Choice.recommendation_id == Recommendation.id)
    ).first()
    return None if row is None else (row[0], row[1])



def entry_for_day(session: Session, business_id: int, day: date) -> DayEntry | None:
    return session.exec(
        select(DayEntry).where(DayEntry.business_id == business_id).where(DayEntry.day == day)
    ).first()


def lines_for_entry(session: Session, entry_id: int) -> list[tuple[ItemLine, Item]]:
    return list(
        session.exec(
            select(ItemLine, Item)
            .where(ItemLine.entry_id == entry_id)
            .where(ItemLine.item_id == Item.id)
            .order_by(Item.name)
        ).all()
    )


def replace_day(
    session: Session,
    business_id: int,
    day: date,
    lines: Iterable[LineInput],
    *,
    day_type: str = "normal",
    source: str = "typed",
) -> DayEntry:
    """Replace a saved day with corrected figures, keeping the old figures in ``Correction``.

    Refuses (``ValueError``) when a corrected closing count of an item that keeps no longer
    matches the opening count of the next saved day. Nothing is written if anything fails.
    """
    old = entry_for_day(session, business_id, day)
    if old is None:
        raise LookupError(f"{day} is not saved")
    lines = list(lines)
    items = items_by_name(session, business_id)
    for ln in lines:
        it = items[ln.item]
        if it.perishable:
            continue
        nxt = session.exec(
            select(ItemLine, DayEntry)
            .where(ItemLine.item_id == it.id)
            .where(ItemLine.entry_id == DayEntry.id)
            .where(DayEntry.business_id == business_id)
            .where(DayEntry.day > day)
            .order_by(DayEntry.day)
            .limit(1)
        ).first()
        if nxt is not None and nxt[0].opening != ln.left:
            raise ValueError(
                f"{ln.item}: {nxt[1].day.isoformat()} started with {nxt[0].opening}, "
                f"so {day.isoformat()} must end with {nxt[0].opening}. Correct that day too, or keep left at {nxt[0].opening}."
            )
    old_lines = [
        {"item": it.name, "opening": ln.opening, "bought": ln.bought, "sold": ln.sold, "left": ln.left,
         "sold_out_time": ln.sold_out_time.isoformat() if ln.sold_out_time else None,
         "unit_cost_paise": ln.unit_cost_paise, "price_paise": ln.price_paise}
        for ln, it in lines_for_entry(session, old.id)
    ]
    session.add(Correction(business_id=business_id, day=day, old_day_type=old.day_type,
                           old_lines_json=json.dumps(old_lines, sort_keys=True)))
    for ln, _ in lines_for_entry(session, old.id):
        session.delete(ln)
    session.flush()
    session.delete(old)
    session.flush()
    return save_day(session, business_id, day, lines, day_type=day_type, source=source)


def acted_plans(session: Session, business_id: int) -> list[tuple[Recommendation, Choice]]:
    """Cards the owner accepted or changed, oldest first."""
    rows = session.exec(
        select(Recommendation, Choice)
        .where(Recommendation.business_id == business_id)
        .where(Choice.recommendation_id == Recommendation.id)
        .where(Choice.decision.in_(("accept", "change")))
        .order_by(Recommendation.for_day)
    ).all()
    return [(r, c) for r, c in rows]


# ---- owners, sign-in and learning (Sprint 2) ------------------------------------

LANGUAGES = ("en", "hi")
SKILL_STATES = ("not_yet_shown", "practising", "shown")
PROGRESS_STATES = ("reading", "read", "passed")


class Owner(SQLModel, table=True):
    """The person who runs a business. Only what sign-in and teaching need is kept."""

    __table_args__ = (CheckConstraint(f"language IN {LANGUAGES}", name="owner_language_known"),)

    id: int | None = Field(default=None, primary_key=True)
    business_id: int = Field(foreign_key="business.id", index=True)
    name: str
    email: str = Field(unique=True, index=True)
    password_hash: str
    language: str = "en"
    consented_at: datetime = Field(default_factory=_utcnow)
    created_at: datetime = Field(default_factory=_utcnow)


class LoginSession(SQLModel, table=True):
    """A signed-in browser. Only a hash of the cookie's token is stored."""

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="owner.id", index=True)
    token_hash: str = Field(unique=True, index=True)
    expires_at: datetime


class SkillEvidence(SQLModel, table=True):
    """One piece of evidence about one skill. The latest row is the current state."""

    __table_args__ = (CheckConstraint(f"state IN {SKILL_STATES}", name="skill_state_known"),)

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="owner.id", index=True)
    skill: str
    state: str
    source: str  # diagnostic | owner | module_test
    detail: str = ""
    created_at: datetime = Field(default_factory=_utcnow)


class Placement(SQLModel, table=True):
    """The level a finished test placed the business at, and the course recommended. The latest row counts."""

    __table_args__ = (CheckConstraint("business_level BETWEEN 1 AND 3 AND course_level BETWEEN 1 AND 3",
                                      name="placement_levels_known"),)

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="owner.id", index=True)
    business_level: int
    course_level: int
    right: int
    asked: int
    answers_json: str
    created_at: datetime = Field(default_factory=_utcnow)


class BusinessProfile(SQLModel, table=True):
    """What the owner makes and dreams of, used to word the course examples. The latest row counts."""

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="owner.id", index=True)
    kind: str
    product: str
    unit: str
    price_paise: int | None = None
    cost_paise: int | None = None
    weekly: int | None = None
    dream: str
    vision: str = ""
    created_at: datetime = Field(default_factory=_utcnow)


class StudyDay(SQLModel, table=True):
    """A day on which the owner studied, and the minutes counted that day."""

    __table_args__ = (UniqueConstraint("owner_id", "day"),)

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="owner.id", index=True)
    day: date
    minutes: int = 0
    last_minute_at: datetime | None = None


class AcademyRun(SQLModel, table=True):
    """One play of an Academy simulation: its state, every decision and the reasons given."""

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="owner.id", index=True)
    module: int
    difficulty: str
    run_json: str
    created_at: datetime = Field(default_factory=_utcnow)
    finished_at: datetime | None = None


class AcademyWork(SQLModel, table=True):
    """Saved work in an Academy module: lessons read, written answers, the portfolio page, the best test."""

    __table_args__ = (UniqueConstraint("owner_id", "module", "kind"),)

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="owner.id", index=True)
    module: int
    kind: str  # lessons | written | portfolio | test
    data_json: str
    updated_at: datetime = Field(default_factory=_utcnow)


class MarketSnapshot(SQLModel, table=True):
    """The last figures read from one public market source. Holds nothing about owners."""

    source: str = Field(primary_key=True)  # prices | dollar
    data_json: str
    fetched_at: datetime


class ChallengeAnswer(SQLModel, table=True):
    """The owner's answer to one day's business challenge."""

    __table_args__ = (UniqueConstraint("owner_id", "day"),)

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="owner.id", index=True)
    day: date
    challenge_id: str
    choice: int
    created_at: datetime = Field(default_factory=_utcnow)


class ModuleProgress(SQLModel, table=True):
    __table_args__ = (
        UniqueConstraint("owner_id", "module_id"),
        CheckConstraint(f"status IN {PROGRESS_STATES}", name="progress_state_known"),
    )

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="owner.id", index=True)
    module_id: str
    status: str
    updated_at: datetime = Field(default_factory=_utcnow)


class TestAttempt(SQLModel, table=True):
    """One simulation test: the questions as shown (with answers, computed by code) and the result."""

    __test__ = False  # not a pytest test class, despite the name

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="owner.id", index=True)
    module_id: str
    questions_json: str
    from_sample: bool = False
    right: int | None = None
    total: int
    passed: bool | None = None
    weak_topics_json: str = "[]"
    created_at: datetime = Field(default_factory=_utcnow)
    answered_at: datetime | None = None


class GeneratedText(SQLModel, table=True):
    """Every model-written text, with what was sent, what came back and whether the number check passed."""

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="owner.id", index=True)
    purpose: str
    cache_key: str = Field(index=True)
    model: str
    settings_json: str
    input_json: str
    output: str
    checker_ok: bool
    shown: str  # the text actually shown: the model's, or the fixed wording if the check failed
    created_at: datetime = Field(default_factory=_utcnow)

