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

from app.records import SKILL_STATES, ModuleProgress, Placement, SkillEvidence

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
        if len(q["options_hi"]) != len(q["options"]) or not q["text_hi"]:
            raise ValueError(f"diagnostic question {q['id']} has incomplete Hindi")
    for q in data["stage_questions"]:
        if not len(q["options"]) == len(q["options_hi"]) == len(q["levels"]) or not set(q["levels"]) <= {1, 2, 3}:
            raise ValueError(f"bad stage question {q['id']}")
    return data


def diagnostic_in(language: str) -> dict:
    """The test worded in one language. Option order never changes, so scoring is the same."""
    d = diagnostic()
    if language != "hi":
        return d
    def hindi(questions: list[dict]) -> list[dict]:
        return [{**q, "text": q["text_hi"], "options": q["options_hi"]} for q in questions]

    return {**d, "note": d["note_hi"], "questions": hindi(d["questions"]),
            "stage_questions": hindi(d["stage_questions"])}


def business_level(answers: Mapping[str, str]) -> tuple[int | None, list[str]]:
    """(1 to 3, ids of unanswered stage questions). None when anything is unanswered.

    Not selling regularly is always level 1. Level 3 needs an established business and
    at least three of the four answers pointing there. Everything between is level 2.
    """
    levels, missing = {}, []
    for q in diagnostic()["stage_questions"]:
        raw = answers.get(q["id"], "")
        if not raw.isdigit() or not 0 <= int(raw) < len(q["options"]):
            missing.append(q["id"])
        else:
            levels[q["id"]] = q["levels"][int(raw)]
    if missing:
        return None, missing
    if levels["s1"] == 1:
        return 1, []
    if levels["s1"] == 3 and list(levels.values()).count(3) >= 3:
        return 3, []
    return 2, []


def course_level(business: int, right: int, asked: int) -> int:
    """The business's own level, or one below when under half the money and stock answers were right."""
    return max(1, business - 1) if 2 * right < asked else business


def record_placement(session: Session, owner_id: int, business: int, results: list[SkillResult],
                     answers: Mapping[str, str]) -> Placement:
    right, asked = sum(r.correct for r in results), sum(r.asked for r in results)
    known = {q["id"] for q in diagnostic()["stage_questions"] + diagnostic()["questions"]}
    row = Placement(owner_id=owner_id, business_level=business, course_level=course_level(business, right, asked),
                    right=right, asked=asked,
                    answers_json=json.dumps({k: v for k, v in answers.items() if k in known}, sort_keys=True))
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def placement(session: Session, owner_id: int) -> Placement | None:
    """The latest placement; None for owners who have not taken the test with stage questions."""
    return session.exec(
        select(Placement).where(Placement.owner_id == owner_id).order_by(Placement.id.desc())).first()


def levels_in(language: str) -> list[dict]:
    """The three course levels worded for the result page."""
    return [{"level": lv["level"], **{k: text_in(lv[k], language) for k in ("name", "title", "about")},
             "modules": [text_in(m["title"], language) for m in lv["modules"]]} for lv in course()["levels"]]


def text_in(pair: list[str], language: str) -> str:
    """One language of a course text. A single entry, such as a number, is the same in both."""
    return pair[-1] if language == "hi" else pair[0]


@lru_cache(maxsize=1)
def course() -> dict:
    """The course with each level's modules. Every text is [English, Hindi]."""
    with (COURSE_DIR / "course.json").open(encoding="utf-8") as f:
        data = json.load(f)
    skills = set(diagnostic()["skills"])
    for level in data["levels"]:
        with (COURSE_DIR / level["modules_file"]).open(encoding="utf-8") as f:
            level["modules"] = json.load(f)
        for m in level["modules"]:
            if m.get("skill") is not None and m["skill"] not in skills:
                raise ValueError(f"module {m['id']} names an unknown skill")
            if not m["questions"] or any(not 0 <= q["s"] < len(m["sections"]) for q in m["questions"]):
                raise ValueError(f"module {m['id']} needs questions that each name one of its sections")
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
    title: list[str]  # [English, Hindi]
    status: str  # locked | open | reading | read | passed
    skippable: bool


@dataclass(frozen=True)
class Plan:
    start_module: str | None  # None when every module is passed or already shown
    levels: list[tuple[dict, list[ModuleView]]]

    def status(self, module_id: str) -> str:
        return next(v.status for _, views in self.levels for v in views if v.id == module_id)


def recommend(skills: Mapping[str, SkillEvidence], done: Mapping[str, str], course_level: int = 1) -> Plan:
    """Which modules are open, and which comes next.

    The first module of the recommended level and of every level below it is open. After
    that, each module opens when the one before is passed. A level above the recommended
    one opens when the level before it is finished. Skills already shown can be skipped.
    """
    shown = {s for s, e in skills.items() if e.state == "shown"}
    levels, waiting, finished = [], [], True
    for level in course()["levels"]:
        views = []
        before = finished or level["level"] <= course_level
        for m in level["modules"]:
            st = done.get(m["id"])
            skippable = m.get("skill") in shown
            views.append(ModuleView(m["id"], m["title"], st or ("open" if before or skippable else "locked"), skippable))
            before = st == "passed" or skippable
            if not before:
                waiting.append((level["level"] < course_level, m["id"]))
        finished = all(v.status == "passed" or v.skippable for v in views)
        levels.append((level, views))
    # the recommended level first, then higher ones, then lower levels as revision
    start = min(waiting, key=lambda w: w[0])[1] if waiting else None
    return Plan(start, levels)
