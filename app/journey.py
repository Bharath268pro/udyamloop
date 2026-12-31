"""The learner's journey: study days, streaks, badges, daily challenge, suggested plan.

Everything shown on the dashboard is worked out here from stored activity. Nothing is
invented: a new learner sees zeros. Study minutes count only while a lesson, test or
challenge page is open and visible (the page reports each minute).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, func, select

from app import learning, personalize
from app.learning import COURSE_DIR, text_in
from app.records import BusinessProfile, ChallengeAnswer, Placement, StudyDay

DAILY_GOAL = 15  # minutes
MAX_MINUTES = 600  # a day
MODULE_ICONS = {
    "l1-idea": "bulb", "l1-product": "star", "l1-margin": "coins", "l1-stock": "box", "l1-records": "book",
    "l1-register": "award", "l2-customers": "user", "l2-marketing": "megaphone", "l2-money": "coins",
    "l2-markets": "store", "l3-expand": "chart", "l3-funding": "coins", "l3-supply": "box", "l3-export": "globe",
}


@lru_cache(maxsize=None)
def _content(name: str) -> list[dict]:
    with (COURSE_DIR / name).open(encoding="utf-8") as f:
        return json.load(f)


def challenges() -> list[dict]:
    return _content("challenges.json")


def library_links(sector: str) -> list[dict]:
    """Official websites, leaving out those meant for another sector."""
    return [x for x in _content("library.json") if x.get("sector", sector) == sector]


def resources(sector: str, language: str, *, module_id: str | None = None) -> list[dict]:
    """Books, videos, courses and papers beyond the course; those in the owner's language come first."""
    found = [r for r in _content("resources.json")
             if r.get("sector", sector) == sector and (module_id is None or module_id in r["modules"])]
    return [{**r, "why": text_in(r["why"], language)} for r in sorted(found, key=lambda r: r["lang"] != language)]


# ---- study days -------------------------------------------------------------------------

def _study_day(session: Session, owner_id: int, day: date) -> StudyDay:
    query = select(StudyDay).where(StudyDay.owner_id == owner_id).where(StudyDay.day == day)
    row = session.exec(query).first()
    if row is None:
        session.add(StudyDay(owner_id=owner_id, day=day))
        try:
            session.commit()
        except IntegrityError:  # another request created it first
            session.rollback()
        row = session.exec(query).one()
    return row


def mark_active(session: Session, owner_id: int, day: date) -> None:
    """The learner studied on this day, however briefly."""
    _study_day(session, owner_id, day)


def add_minute(session: Session, owner_id: int, day: date, now: datetime | None = None) -> bool:
    """Count one minute of study; at most one per real minute, however many pages are open."""
    now = now or datetime.now(timezone.utc)
    row = _study_day(session, owner_id, day)
    last = row.last_minute_at
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    if (last is not None and now - last < timedelta(seconds=55)) or row.minutes >= MAX_MINUTES:
        return False
    row.minutes += 1
    row.last_minute_at = now
    session.add(row)
    session.commit()
    return True


def streak(days: set[date], today: date) -> int:
    """Days in a row up to today. Yesterday still counts until today is over."""
    day = today if today in days else today - timedelta(days=1)
    n = 0
    while day in days:
        n, day = n + 1, day - timedelta(days=1)
    return n


def longest_streak(days: set[date]) -> int:
    best = run = 0
    before = None
    for d in sorted(days):
        run = run + 1 if before == d - timedelta(days=1) else 1
        best, before = max(best, run), d
    return best


# ---- today's business challenge ----------------------------------------------------------

def challenge_answer(session: Session, owner_id: int, day: date) -> ChallengeAnswer | None:
    return session.exec(select(ChallengeAnswer).where(ChallengeAnswer.owner_id == owner_id)
                        .where(ChallengeAnswer.day == day)).first()


def todays_challenge(day: date) -> dict:
    return challenges()[day.toordinal() % len(challenges())]


def answer_challenge(session: Session, owner_id: int, day: date, choice: str) -> None:
    """Keep the first answer of the day. Raises ValueError for an unknown choice."""
    challenge = todays_challenge(day)
    if not (choice.isascii() and choice.isdigit()) or int(choice) >= len(challenge["options"]):
        raise ValueError(choice)
    if challenge_answer(session, owner_id, day) is None:
        session.add(ChallengeAnswer(owner_id=owner_id, day=day, challenge_id=challenge["id"], choice=int(choice)))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
    mark_active(session, owner_id, day)


def challenge_view(session: Session, owner_id: int, p: BusinessProfile, day: date, language: str) -> dict:
    """Today's question worded for the learner's business, with feedback once answered."""
    c, values = todays_challenge(day), personalize.slots(p, language)
    given = challenge_answer(session, owner_id, day)
    chosen = given.choice if given and given.challenge_id == c["id"] and given.choice < len(c["options"]) else None
    options = [{"text": text_in(o["t"], language).format_map(values), "good": o["good"],
                "feedback": text_in(o["f"], language).format_map(values)} for o in c["options"]]
    return {"icon": c["icon"], "text": text_in(c["q"], language).format_map(values), "options": options,
            "chosen": chosen, "answered": given is not None}


# ---- summary, badges and plan ---------------------------------------------------------------

def percent(part: int, whole: int) -> int:
    return round(100 * part / whole) if whole else 0


@dataclass(frozen=True)
class Badge:
    key: str
    icon: str
    earned: bool


@dataclass(frozen=True)
class Summary:
    levels: list[dict]  # level, tag, title, about, passed, total, percent, done
    passed: int
    total: int
    certificates: int
    minutes_total: int
    minutes_today: int
    streak: int
    longest: int
    challenges: int
    week: list[dict]  # Monday to Sunday: day, minutes, active, today
    active_days: set[date]
    badges: list[Badge]

    @property
    def percent(self) -> int:
        return percent(self.passed, self.total)

    @property
    def goal_percent(self) -> int:
        return min(100, percent(self.minutes_today, DAILY_GOAL))

    @property
    def hours(self) -> str:
        return f"{self.minutes_total / 60:.1f}".removesuffix(".0")


def summary(session: Session, owner_id: int, plan: learning.Plan, today: date, language: str) -> Summary:
    levels = []
    for level, views in plan.levels:
        done = sum(v.status == "passed" for v in views)
        levels.append({"level": level["level"], **{k: text_in(level[k], language) for k in ("tag", "title", "about")},
                       "passed": done, "total": len(views), "percent": percent(done, len(views)),
                       "done": done == len(views)})
    rows = {r.day: r.minutes for r in session.exec(select(StudyDay).where(StudyDay.owner_id == owner_id)).all()}
    days = set(rows)
    answered = session.exec(select(func.count()).select_from(ChallengeAnswer)
                            .where(ChallengeAnswer.owner_id == owner_id)).one()
    monday = today - timedelta(days=today.weekday())
    week = [{"day": d, "minutes": rows.get(d, 0), "active": d in days, "today": d == today}
            for d in (monday + timedelta(days=i) for i in range(7))]
    passed, longest = sum(lv["passed"] for lv in levels), longest_streak(days)
    badges = [
        Badge("start", "star", True), Badge("module", "book", passed >= 1), Badge("streak3", "flame", longest >= 3),
        Badge("streak7", "flame", longest >= 7), Badge("challenge5", "bulb", answered >= 5),
        *(Badge(f"level{lv['level']}", "award", lv["done"]) for lv in levels),
    ]
    return Summary(levels, passed, sum(lv["total"] for lv in levels), sum(lv["done"] for lv in levels),
                   sum(rows.values()), rows.get(today, 0), streak(days, today), longest, answered, week, days, badges)


@dataclass(frozen=True)
class PlanItem:
    day: date
    kind: str  # lesson | activity | task | study
    title: str
    href: str


def suggested_plan(plan: learning.Plan, p: BusinessProfile, today: date, language: str, words: dict[str, str],
                   *, challenge_done: bool) -> list[PlanItem]:
    """A gentle week built from what comes next. It is a suggestion, not a stored timetable."""
    upcoming = [v for _, views in plan.levels for v in views if v.status != "passed" and not v.skippable]
    ids = [v.id for v in upcoming]
    if plan.start_module in ids:
        upcoming = upcoming[ids.index(plan.start_module):]
    items = []
    if not challenge_done:
        items.append(PlanItem(today, "activity", words["today_challenge"], "/#challenge"))
    if upcoming:
        first = upcoming[0]
        title = text_in(first.title, language)
        items += [PlanItem(today, "lesson", title, f"/learn/{first.id}"),
                  PlanItem(today + timedelta(days=1), "task", words["plan_task"].format(title=title), f"/learn/{first.id}#task"),
                  PlanItem(today + timedelta(days=2), "study", words["plan_test"].format(title=title), f"/learn/{first.id}/test")]
    if len(upcoming) > 1:
        items.append(PlanItem(today + timedelta(days=3), "lesson", text_in(upcoming[1].title, language), "/learn"))
    items.append(PlanItem(today + timedelta(days=5), "activity", words["plan_review"], "/today"))
    return sorted(items, key=lambda i: i.day)


def notices(session: Session, owner_id: int, today: date, words: dict[str, str], placed: Placement | None) -> list[tuple[str, str]]:
    """(text, link) for the bell: only things the learner can do now."""
    if placed is None:
        return [(words["notice_test"], "/diagnostic")]
    if personalize.profile(session, owner_id) is None:
        return [(words["notice_business"], "/business")]
    return [] if challenge_answer(session, owner_id, today) else [(words["notice_challenge"], "/#challenge")]
