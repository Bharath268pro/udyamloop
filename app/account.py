"""The owner's own data: export everything, or delete everything.

Export leaves out the password hash and sign-in tokens. Delete removes the owner, their
business and every record that belongs to either, in one transaction. The market price
snapshots are shared by everyone and hold nothing about any owner, so they stay.
"""

from __future__ import annotations

import json
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlmodel import Session, SQLModel, select

from app.records import (
    AcademyRun, AcademyWork, Business, BusinessProfile, ChallengeAnswer, Choice, Correction, DayEntry,
    GeneratedText, Item, ItemLine, LoginSession, ModuleProgress, Owner, Placement, Recommendation, SkillEvidence,
    StudyDay, TestAttempt,
)

_LEAVE_OUT = {"password_hash", "token_hash"}

# Every table that holds an owner_id. A test checks this list covers all of them.
OWNER_TABLES: dict[str, type[SQLModel]] = {
    "placement": Placement, "business_profile": BusinessProfile, "skill_evidence": SkillEvidence,
    "lesson_progress": ModuleProgress, "test_attempts": TestAttempt, "study_days": StudyDay,
    "challenge_answers": ChallengeAnswer, "academy_runs": AcademyRun, "academy_work": AcademyWork,
    "generated_texts": GeneratedText, "sign_ins": LoginSession,
}
# Every table that holds a business_id, besides the owner.
BUSINESS_TABLES: dict[str, type[SQLModel]] = {
    "items": Item, "days": DayEntry, "corrections": Correction, "recommendations": Recommendation,
}


def _row(obj: SQLModel) -> dict[str, Any]:
    out = {}
    for k, v in obj.model_dump().items():
        if k in _LEAVE_OUT:
            continue
        if isinstance(v, (datetime, date, time)):
            v = v.isoformat()
        elif isinstance(v, Decimal):
            v = str(v)
        elif isinstance(v, str) and k.endswith("_json"):
            try:
                v = json.loads(v)
            except ValueError:
                pass
        out[k] = v
    return out


def _rows(session: Session, model: type[SQLModel], column: str, value: int) -> list:
    return list(session.exec(select(model).where(getattr(model, column) == value).order_by(model.id)).all())


def export_data(session: Session, owner: Owner) -> dict[str, Any]:
    biz = session.get(Business, owner.business_id)
    data: dict[str, Any] = {
        "exported_by": "UdyamiSaathi prototype",
        "note": "Money is in paise (100 paise = ₹1). Your password and sign-in tokens are not included.",
        "owner": _row(owner),
        "business": _row(biz),
    }
    for key, model in BUSINESS_TABLES.items():
        data[key] = [_row(r) for r in _rows(session, model, "business_id", biz.id)]
    entry_ids = [d["id"] for d in data["days"]]
    data["item_lines"] = [_row(r) for r in session.exec(
        select(ItemLine).where(ItemLine.entry_id.in_(entry_ids)).order_by(ItemLine.id)).all()] if entry_ids else []
    rec_ids = [r["id"] for r in data["recommendations"]]
    data["choices"] = [_row(r) for r in session.exec(
        select(Choice).where(Choice.recommendation_id.in_(rec_ids))).all()] if rec_ids else []
    for key, model in OWNER_TABLES.items():
        if key != "sign_ins":
            data[key] = [_row(r) for r in _rows(session, model, "owner_id", owner.id)]
    return data


def delete_account(session: Session, owner: Owner) -> None:
    """Remove the owner and their business with everything in them. Commits once at the end."""
    biz_id = owner.business_id
    for model in OWNER_TABLES.values():
        for r in _rows(session, model, "owner_id", owner.id):
            session.delete(r)
    for rec in _rows(session, Recommendation, "business_id", biz_id):
        for c in _rows(session, Choice, "recommendation_id", rec.id):
            session.delete(c)
    for e in _rows(session, DayEntry, "business_id", biz_id):
        for ln in _rows(session, ItemLine, "entry_id", e.id):
            session.delete(ln)
    session.flush()
    for model in (Recommendation, Correction, DayEntry, Item):
        for r in _rows(session, model, "business_id", biz_id):
            session.delete(r)
    session.flush()
    session.delete(owner)
    session.flush()
    biz = session.get(Business, biz_id)
    if biz is not None and session.exec(select(Owner).where(Owner.business_id == biz_id)).first() is None:
        session.delete(biz)
    session.commit()
