"""Diagnostic test, skill record, course recommendation and module progress.

Scores belong to skills, never to the person: each skill is "not yet shown", "practising"
or "shown", with the evidence behind it, and the owner can correct any of them.
Course content lives in ``data/course``; lectures are drafts until the team reviews them.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Mapping

from sqlmodel import Session, select

from app.records import SKILL_STATES, ModuleProgress, SkillEvidence

COURSE_DIR = Path(__file__).resolve().parent.parent / "data" / "course"
STATE_WORDS = {"not_yet_shown": "not yet shown", "practising": "practising", "shown": "shown"}


@lru_cache(maxsize=1)
def diagnostic() -> dict:
    with (COURSE_DIR / "diagnostic.json").open(encoding="utf-8") as f:
        data = json.load(f)
    skills = set(data["skills"])
    for q in data["questions"]:
        if q["skill"] not in skills or not 0 <= q["answer"] < len(q["options"]):
            raise ValueError(f"bad diagnostic question {q['id']}")
    return data


@lru_cache(maxsize=1)
def course() -> dict:
    with (COURSE_DIR / "course.json").open(encoding="utf-8") as f:
        data = json.load(f)
    skills = set(diagnostic()["skills"])
    for level in data["levels"]:
        for m in level["modules"]:
            if m["skill"] not in skills:
                raise ValueError(f"module {m['id']} names an unknown skill")
            if level["written"] and not m.get("lecture", {}).get("en"):
                raise ValueError(f"module {m['id']} has no English lecture")
    return data


def module(module_id: str) -> tuple[dict, dict] | None:
    """(level, module) for a module id, or None."""
    for level in course()["levels"]:
        for m in level["modules"]:
            if m["id"] == module_id:
                return level, m
    return None


@dataclass(frozen=True)
class SkillResult:
    skill: str
    title: str
    correct: int
    asked: int
    state: str


def score(answers: Mapping[str, str]) -> tuple[list[SkillResult], list[str]]:
    """Score submitted answers per skill. Returns (results, ids of unanswered questions)."""
    d = diagnostic()
    missing, tally = [], {s: [0, 0] for s in d["skills"]}
    for q in d["questions"]:
        raw = answers.get(q["id"], "")
        if not raw.isdigit() or not 0 <= int(raw) < len(q["options"]):
            missing.append(q["id"])
            continue
        tally[q["skill"]][1] += 1
        tally[q["skill"]][0] += int(raw) == q["answer"]
    results = []
    for skill, (right, asked) in tally.items():
        share = right / asked if asked else 0
        state = "shown" if share == 1 else "practising" if share >= 0.5 else "not_yet_shown"
        results.append(SkillResult(skill, d["skills"][skill], right, asked, state))
    return results, missing


def record_diagnostic(session: Session, owner_id: int, results: list[SkillResult]) -> None:
    for r in results:
        session.add(SkillEvidence(owner_id=owner_id, skill=r.skill, state=r.state, source="diagnostic",
                                  detail=f"{r.correct} of {r.asked} diagnostic questions right"))
    session.commit()


def correct_skill(session: Session, owner_id: int, skill: str, state: str) -> None:
    """The owner says a skill state is wrong. Their word is recorded as new evidence."""
    if skill not in diagnostic()["skills"] or state not in SKILL_STATES:
        raise ValueError("unknown skill or state")
    session.add(SkillEvidence(owner_id=owner_id, skill=skill, state=state, source="owner",
                              detail="changed by the owner"))
    session.commit()


def current_skills(session: Session, owner_id: int) -> dict[str, SkillEvidence]:
    """Latest evidence per skill; empty if the diagnostic test is not done."""
    rows = session.exec(
        select(SkillEvidence).where(SkillEvidence.owner_id == owner_id).order_by(SkillEvidence.id)
    ).all()
    latest: dict[str, SkillEvidence] = {}
    for r in rows:
        latest[r.skill] = r
    return latest


def progress(session: Session, owner_id: int) -> dict[str, str]:
    rows = session.exec(select(ModuleProgress).where(ModuleProgress.owner_id == owner_id)).all()
    return {r.module_id: r.status for r in rows}


def mark(session: Session, owner_id: int, module_id: str, status: str) -> None:
    """Move a module forward; never back (read does not undo passed)."""
    order = {"reading": 0, "read": 1, "passed": 2}
    row = session.exec(
        select(ModuleProgress).where(ModuleProgress.owner_id == owner_id).where(ModuleProgress.module_id == module_id)
    ).first()
    if row is None:
        session.add(ModuleProgress(owner_id=owner_id, module_id=module_id, status=status))
    elif order[status] > order[row.status]:
        row.status = status
        session.add(row)
    session.commit()


@dataclass(frozen=True)
class ModuleView:
    id: str
    title: str
    skill: str
    status: str  # locked | open | reading | read | passed | not_written
    skippable: bool


@dataclass(frozen=True)
class Plan:
    level: int
    reason: str
    start_module: str | None
    levels: list[tuple[dict, list[ModuleView]]]


def recommend(skills: Mapping[str, SkillEvidence], done: Mapping[str, str]) -> Plan:
    """Pick the level and first module from the skill record. Level 2 and 3 are not written yet."""
    shown = {s for s, e in skills.items() if e.state == "shown"}
    all_skills = set(diagnostic()["skills"])
    levels = []
    start = None
    for level in course()["levels"]:
        views, prev_done = [], True
        for m in level["modules"]:
            if not level["written"]:
                views.append(ModuleView(m["id"], m["title"], m["skill"], "not_written", False))
                continue
            st = done.get(m["id"])
            skippable = m["skill"] in shown
            status = st or ("open" if prev_done or skippable else "locked")
            views.append(ModuleView(m["id"], m["title"], m["skill"], status, skippable))
            if start is None and status not in ("passed",) and not skippable:
                start = m["id"]
            prev_done = st in ("read", "passed") or skippable
        levels.append((level, views))
    if shown == all_skills:
        reason = "You showed all three skills. Level 2 is being written; Level 1 is open for a refresher."
        level_no = 2
    else:
        weak = [diagnostic()["skills"][s] for s in diagnostic()["skills"] if s not in shown]
        reason = "Start with Level 1. Focus on: " + ", ".join(w.lower() for w in weak) + "."
        level_no = 1
    return Plan(level_no, reason, start, levels)
