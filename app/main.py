"""Owner-facing pages: sign-in, the learning flow, today's card, entering a day and products.

Server-rendered HTML forms. Pages work without JavaScript; it only
adds reading aloud, the price simulator and counting study minutes. Every page except
the welcome page, sign-up and sign-in needs a signed-in owner, and shows only that owner's business.
Safety headers, the same-site check on forms and the limits on password guessing are in app/security.py.
Prototype: no password reset by email.

Run:  uv run uvicorn app.main:create_app --factory --port 8000
"""

# No "from __future__ import annotations": FastAPI must see the real types of the
# dependencies defined inside create_app.

import calendar
import hmac
import json
import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Callable, Iterator

from fastapi import Depends, FastAPI, Form, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import account, academy, auth, i18n, journey, learning, market, personalize, products, security, simulation
from app.capture import DAY_TYPE_WORDS, confirm_day, correct_day, run_entry
from app.calc import format_rupees
from app.cards import Card, make_card, numbers_in
from app.config import Settings, load_settings
from app.models import ExtractionModel, StandInModel
from app.outcome import OutcomeView, outcome, outcome_view
from app.recommend import purchase_findings
from app.records import (
    Business, BusinessProfile, Item, Owner, Placement, SkillEvidence, TestAttempt, acted_plans, choice_for_day, day_records, entries, entry_for_day, lines_for_entry, make_engine,
    paise_to_rupees, record_choice, seed_sample,
)
from app.sample import load_diary
from app.writer import TemplateWriter, Writer, default_writer, personalized_example

APP_DIR = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(APP_DIR / "templates"))
TEMPLATES.env.filters["money"] = lambda n: Decimal(str(n))
TEMPLATES.env.globals["static_version"] = int(max(f.stat().st_mtime for f in (APP_DIR / "static").iterdir()))
ERROR_WORDS = {
    "changed": "The advice changed since the page loaded. Please look at it again.",
    "number": "Please type a whole number, such as 12.",
    "decision": "That answer was not understood. Please press one of the buttons.",
    "already": "You already answered for tomorrow.",
}
RESOURCE_TYPES = ("video", "course", "book", "paper")
DECISION_WORDS = {
    "accept": "you will buy {qty}",
    "change": "you will buy {qty}",
    "postpone": "not tomorrow",
    "reject": "you said no",
}


class LoginRequired(Exception):
    """Raised by the sign-in check; answered with a redirect to /login."""


class CourseSetupNeeded(Exception):
    """A course page cannot be shown yet; answered with a redirect to the page that can fix it."""

    def __init__(self, path: str) -> None:
        super().__init__(path)
        self.path = path


def _business(session: Session, request: Request) -> Business:
    """The signed-in owner's business. Every page reads only this business's records."""
    return session.get(Business, request.state.owner.business_id)


def _labels(session: Session, business_id: int) -> dict[str, str]:
    items = session.exec(select(Item).where(Item.business_id == business_id)).all()
    return {it.name: (it.label_en or it.name) for it in items}


def _card(session: Session, biz: Business, day_type: str) -> Card:
    active = {it.name for it in session.exec(select(Item).where(Item.business_id == biz.id)).all() if it.active}
    findings = [f for f in purchase_findings(day_records(session, biz.id), day_type) if f.item in active]
    return make_card(findings, _labels(session, biz.id), day_type)


def _latest_outcome(session: Session, biz: Business, today: date) -> OutcomeView | None:
    """What happened after the most recent plan that has started, if any."""
    plans = [(r, c) for r, c in acted_plans(session, biz.id) if r.for_day <= today]
    if not plans:
        return None
    rec, choice = plans[-1]
    later = [r.for_day for r, _ in acted_plans(session, biz.id) if r.item == rec.item and r.for_day > rec.for_day]
    o = outcome(
        day_records(session, biz.id), item=rec.item, day_type=rec.day_type, for_day=rec.for_day,
        planned_qty=choice.chosen_qty, until=min(later) if later else None,
    )
    return outcome_view(o, _labels(session, biz.id).get(rec.item, rec.item))


def _entry_text(session: Session, entry_id: int) -> str:
    """A saved day written back in the typed-entry format, for correcting it."""
    out = []
    for ln, it in lines_for_entry(session, entry_id):
        words = f"{it.name} bought {ln.bought} sold {ln.sold} left {ln.left}"
        if not it.perishable:
            words += f" opening {ln.opening}"
        if ln.sold_out_time is not None:
            words += f" soldout {ln.sold_out_time.strftime('%H:%M')}"
        out.append(words)
    return "\n".join(out)


def _day_type(value: str) -> str:
    return value if value in DAY_TYPE_WORDS else "normal"


def create_app(
    settings: Settings | None = None,
    *,
    engine: Engine | None = None,
    today: Callable[[], date] = date.today,
    model: ExtractionModel | None = None,
    writer: Writer | None = None,
    fetch_market: market.Fetch | None = None,
) -> FastAPI:
    settings = settings or load_settings()
    engine = engine or make_engine(settings.database_url)
    model = model or StandInModel()
    writer = writer or default_writer()
    prices = market.Market(fetch_market or (market.fetch_json if settings.live_market else None))

    app = FastAPI(title="UdyamLoop prototype", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    app.middleware("http")(security.middleware(https=settings.secure_cookies, session_cookie=auth.COOKIE))
    WINDOW = 15 * 60
    login_by_email, login_by_address = security.Limiter(8, WINDOW), security.Limiter(30, WINDOW)
    signup_by_address, delete_by_owner = security.Limiter(10, WINDOW), security.Limiter(5, WINDOW)

    @app.exception_handler(LoginRequired)
    async def _to_login(request: Request, exc: LoginRequired) -> RedirectResponse:
        return RedirectResponse("/login", status_code=303)

    @app.exception_handler(CourseSetupNeeded)
    async def _to_setup(request: Request, exc: CourseSetupNeeded) -> RedirectResponse:
        return RedirectResponse(exc.path, status_code=303)

    def get_session() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    SessionDep = Annotated[Session, Depends(get_session)]

    def current_owner(request: Request, session: SessionDep) -> Owner:
        owner = auth.owner_for_token(session, request.cookies.get(auth.COOKIE))
        if owner is None:
            raise LoginRequired()
        request.state.owner = owner
        request.state.shell = lambda: shell(session, owner)
        return owner

    def shell(session: Session, owner: Owner) -> dict:
        """What the header needs on every signed-in page."""
        language = i18n.pick(owner.language)
        t = i18n.TEXT[language]
        placed = learning.placement(session, owner.id)
        level = learning.course()["levels"][placed.business_level - 1] if placed else None
        return {"lang": language, "t": t, "name": owner.name, "initial": owner.name[:1].upper(),
                "level": learning.text_in(level["name"], language) if level else None,
                "notices": journey.notices(session, owner.id, today(), t, placed)}

    OwnerDep = Annotated[Owner, Depends(current_owner)]

    def entry_form(request: Request, session: Session, *, day: str, day_type: str, text: str,
                   questions: tuple[str, ...] = (), status: int = 200, mode: str = "new",
                   saved_link: str | None = None) -> HTMLResponse:
        biz = _business(session, request)
        active = sorted(it.name for it in products.all_items(session, biz.id) if it.active)
        return TEMPLATES.TemplateResponse(
            request, "entry.html",
            {"biz": biz, "day": day, "day_type": day_type, "day_types": DAY_TYPE_WORDS, "text": text,
             "questions": questions, "items": active, "mode": mode, "saved_link": saved_link,
             "model_name": model.name, "max_day": today().isoformat()},
            status_code=status,
        )

    def parse_day(raw: str) -> date | str:
        try:
            d = date.fromisoformat(raw)
        except ValueError:
            return "Please choose a date."
        if d > today():
            return "That date is in the future. Enter a day that has already happened."
        return d

    def public_page(request: Request, name: str, context: dict, *, lang: str | None = None,
                    status: int = 200) -> HTMLResponse:
        """A page seen before sign-in, in the language picked by ?lang= or remembered in a cookie."""
        language = i18n.pick(lang, request.cookies.get(i18n.LANG_COOKIE))
        resp = TEMPLATES.TemplateResponse(
            request, name, {**context, "lang": language, "t": i18n.TEXT[language]}, status_code=status)
        if lang in i18n.TEXT:
            resp.set_cookie(i18n.LANG_COOKIE, lang, max_age=365 * 86400, httponly=True, samesite="lax",
                            secure=settings.secure_cookies)
        return resp

    def page_language(request: Request) -> str:
        return i18n.pick(request.cookies.get(i18n.LANG_COOKIE))

    @app.get("/", response_class=HTMLResponse)
    def front_page(request: Request, session: SessionDep, lang: str | None = None) -> HTMLResponse:
        try:
            owner = current_owner(request, session)
        except LoginRequired:
            return public_page(request, "welcome.html", {}, lang=lang)
        placed, profile, plan = course_plan(session, owner)
        w = words(request)
        language, t, now = w["lang"], w["t"], today()
        done = journey.summary(session, owner.id, plan, now, language)
        challenge = journey.challenge_view(session, owner.id, profile, now, language)
        next_id = plan.start_module
        next_module = personalize.lesson(learning.module(next_id)[1], profile, language) if next_id else None
        return TEMPLATES.TemplateResponse(
            request, "dashboard.html",
            {"biz": _business(session, request), "s": done, "goal": journey.DAILY_GOAL, "next": next_module,
             "challenge": challenge,
             "plan_items": journey.suggested_plan(plan, profile, now, language, t, challenge_done=challenge["answered"]),
             "day_names": i18n.DAYS[language], "today": now,
             "current": done.levels[placed.course_level - 1], **w})

    @app.post("/challenge")
    async def challenge_submit(request: Request, session: SessionDep, owner: OwnerDep) -> RedirectResponse:
        course_plan(session, owner)
        try:
            journey.answer_challenge(session, owner.id, today(), str((await request.form()).get("choice", "")))
        except ValueError:
            pass  # nothing chosen: the question is simply shown again
        return RedirectResponse("/#challenge", status_code=303)

    @app.post("/study/minute", status_code=204)
    def study_minute(session: SessionDep, owner: OwnerDep) -> Response:
        journey.add_minute(session, owner.id, today())
        return Response(status_code=204)

    @app.get("/calendar", response_class=HTMLResponse)
    def calendar_page(request: Request, session: SessionDep, owner: OwnerDep, month: str = "") -> HTMLResponse:
        _, profile, plan = course_plan(session, owner)
        w, now = words(request), today()
        try:
            first = date.fromisoformat(f"{month}-01")
            if not 2000 <= first.year <= 2100:
                raise ValueError(month)
        except ValueError:
            first = now.replace(day=1)
        done = journey.summary(session, owner.id, plan, now, w["lang"])
        items = journey.suggested_plan(plan, profile, now, w["lang"], w["t"],
                                       challenge_done=journey.challenge_answer(session, owner.id, now) is not None)
        return TEMPLATES.TemplateResponse(
            request, "calendar.html",
            {"biz": _business(session, request), "first": first, "today": now, "s": done, "plan_items": items,
             "weeks": calendar.Calendar().monthdatescalendar(first.year, first.month),
             "before": (first - timedelta(days=1)).strftime("%Y-%m"), "after": (first + timedelta(days=32)).strftime("%Y-%m"),
             "day_names": i18n.DAYS[w["lang"]], "month_names": i18n.MONTHS[w["lang"]], **w})

    @app.get("/progress", response_class=HTMLResponse)
    def progress_page(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse:
        _, _, plan = course_plan(session, owner)
        w = words(request)
        results = session.exec(select(TestAttempt).where(TestAttempt.owner_id == owner.id)
                               .where(TestAttempt.answered_at.is_not(None)).order_by(TestAttempt.id.desc()).limit(8)).all()
        titles = {m["id"]: learning.text_in(m["title"], w["lang"]) for lv in learning.course()["levels"] for m in lv["modules"]}
        return TEMPLATES.TemplateResponse(
            request, "progress.html",
            {"biz": _business(session, request), "s": journey.summary(session, owner.id, plan, today(), w["lang"]),
             "results": [(titles.get(a.module_id, a.module_id), a) for a in results],
             "day_names": i18n.DAYS[w["lang"]], **w})

    @app.get("/certificate/{level_no}", response_class=HTMLResponse)
    def certificate(request: Request, session: SessionDep, owner: OwnerDep, level_no: int) -> HTMLResponse:
        _, _, plan = course_plan(session, owner)
        w = words(request)
        level = next((lv for lv in journey.summary(session, owner.id, plan, today(), w["lang"]).levels
                      if lv["level"] == level_no and lv["done"]), None)
        if level is None:
            raise CourseSetupNeeded("/progress")
        return TEMPLATES.TemplateResponse(
            request, "certificate.html", {"biz": None, "level": level, "owner": owner, **w})

    @app.get("/library", response_class=HTMLResponse)
    def library_page(request: Request, session: SessionDep, owner: OwnerDep, q: str = "", kind: str = "") -> HTMLResponse:
        _, profile, plan = course_plan(session, owner)
        w = words(request)
        q, kind = " ".join(q.split())[:60], kind if kind in RESOURCE_TYPES else ""
        titles = {m["id"]: learning.text_in(m["title"], w["lang"]) for lv in learning.course()["levels"] for m in lv["modules"]}
        sector = personalize.sectors()["kinds"][profile.kind]["sector"]
        found = []
        for r in journey.resources(sector, w["lang"]):
            r["topics"] = [titles[m] for m in r["modules"]]
            r["now"] = plan.start_module in r["modules"]
            if kind in ("", r["type"]) and q.casefold() in " ".join([r["title"], r["by"], r["why"], *r["topics"]]).casefold():
                found.append(r)
        links = [{"url": x["url"], "icon": x["icon"], "title": learning.text_in(x["title"], w["lang"]),
                  "about": learning.text_in(x["about"], w["lang"])} for x in journey.library_links(sector)]
        links = [x for x in links if not kind and q.casefold() in f"{x['title']} {x['about']}".casefold()]
        browsing = not q and not kind
        return TEMPLATES.TemplateResponse(
            request, "library.html",
            {"biz": _business(session, request), "q": q, "kind": kind, "kinds": RESOURCE_TYPES, "found": found,
             "now": [r for r in found if r["now"]] if browsing else [], "next_title": titles.get(plan.start_module),
             "links": links, "profile": profile, "months": i18n.MONTHS[w["lang"]], "rupees": personalize.rupees,
             "market": market.view(prices.latest(session, today()), profile.kind, sector, w["lang"]) if browsing else None,
             **w})

    @app.get("/simulator", response_class=HTMLResponse)
    def simulator_page(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse:
        _, profile, _ = course_plan(session, owner)
        return TEMPLATES.TemplateResponse(
            request, "simulator.html",
            {"biz": _business(session, request), "profile": profile, "sim": personalize.figures(profile), **words(request)})

    def settings_view(request: Request, session: Session, owner: Owner, *, delete_error: bool = False,
                      status: int = 200) -> HTMLResponse:
        return TEMPLATES.TemplateResponse(
            request, "settings.html",
            {"biz": _business(session, request), "owner": owner, "delete_error": delete_error,
             "uses_model": not isinstance(writer, TemplateWriter), **words(request)}, status_code=status)

    @app.get("/settings", response_class=HTMLResponse)
    def settings_page(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse:
        return settings_view(request, session, owner)

    @app.get("/me/export")
    def export_me(request: Request, session: SessionDep, owner: OwnerDep) -> JSONResponse:
        return JSONResponse(account.export_data(session, owner),
                            headers={"Content-Disposition": 'attachment; filename="udyamisaathi-my-data.json"',
                                     "Cache-Control": "no-store"})

    @app.post("/me/delete", response_model=None)
    def delete_me(request: Request, session: SessionDep, owner: OwnerDep, password: Annotated[str, Form()] = "",
                  confirm: Annotated[str, Form()] = "") -> HTMLResponse | RedirectResponse:
        key = f"owner:{owner.id}"
        if delete_by_owner.blocked(key):
            return settings_view(request, session, owner, delete_error=True, status=429)
        if confirm != "on" or not auth.verify_password(password, owner.password_hash):
            delete_by_owner.fail(key)
            return settings_view(request, session, owner, delete_error=True, status=422)
        account.delete_account(session, owner)
        resp = RedirectResponse("/signup?deleted=1", status_code=303)
        resp.delete_cookie(auth.COOKIE)
        return resp

    @app.get("/today", response_class=HTMLResponse)
    def home(request: Request, session: SessionDep, owner: OwnerDep, day_type: str = "normal",
             saved_day: str | None = None, word: str = "saved", error: str | None = None) -> HTMLResponse:
        biz = _business(session, request)
        day_type = _day_type(day_type)
        for_day = today() + timedelta(days=1)
        answered = choice_for_day(session, biz.id, for_day)
        card = None if answered else _card(session, biz, day_type)
        answer_words = None
        if answered:
            rec, choice = answered
            answer_words = DECISION_WORDS[choice.decision].format(qty=choice.chosen_qty)
        saved = entries(session, biz.id)
        return TEMPLATES.TemplateResponse(
            request, "home.html",
            {"biz": biz, "card": card, "day_type": day_type, "day_types": DAY_TYPE_WORDS,
             "for_day": for_day, "answered": answered, "answer_words": answer_words,
             "last_day": saved[-1].day if saved else None, "days_saved": len(saved),
             "saved_day": saved_day, "saved_word": "Corrected" if word == "corrected" else "Saved", "error": ERROR_WORDS.get(error or "", None),
             "outcome": _latest_outcome(session, biz, today())},
        )

    @app.post("/choice")
    def choose(
        request: Request,
        session: SessionDep, owner: OwnerDep,
        day_type: Annotated[str, Form()],
        item: Annotated[str, Form()],
        kind: Annotated[str, Form()],
        decision: Annotated[str, Form()],
        chosen_qty: Annotated[str, Form()] = "",
        reason: Annotated[str, Form()] = "",
    ) -> RedirectResponse:
        biz = _business(session, request)
        day_type = _day_type(day_type)
        card = _card(session, biz, day_type)  # recompute: never trust figures sent back by the browser
        back = f"/today?day_type={day_type}"
        if not card.actionable or card.item != item or card.kind != kind:
            return RedirectResponse(back + "&error=changed", status_code=303)
        qty: int | None = None
        if decision == "change":
            if not chosen_qty.strip().isdigit() or int(chosen_qty) > 9999:
                return RedirectResponse(back + "&error=number", status_code=303)
            qty = int(chosen_qty)
        try:
            record_choice(
                session, biz.id, for_day=today() + timedelta(days=1), day_type=day_type,
                item=card.item, kind=card.kind, current_qty=card.current_qty, suggested_qty=card.suggested_qty,
                card_text=card.text, figures=card.quoted, template=card.template,
                decision=decision, chosen_qty=qty, reason=reason,
            )
        except ValueError:
            session.rollback()
            return RedirectResponse(back + "&error=decision", status_code=303)
        except IntegrityError:
            session.rollback()
            return RedirectResponse(back + "&error=already", status_code=303)
        return RedirectResponse(back, status_code=303)

    @app.get("/entry", response_class=HTMLResponse)
    def entry_page(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse:
        return entry_form(request, session, day=today().isoformat(), day_type="normal", text="")

    @app.post("/entry", response_class=HTMLResponse)
    def entry_check(
        request: Request,
        session: SessionDep, owner: OwnerDep,
        day: Annotated[str, Form()],
        day_type: Annotated[str, Form()],
        text: Annotated[str, Form()] = "",
        action: Annotated[str, Form()] = "check",
        mode: Annotated[str, Form()] = "new",
    ) -> HTMLResponse:
        mode = "correct" if mode == "correct" else "new"
        if action == "edit":
            return entry_form(request, session, day=day, day_type=day_type, text=text, mode=mode)
        parsed = parse_day(day)
        if isinstance(parsed, str):
            return entry_form(request, session, day=day, day_type=day_type, text=text, questions=(parsed,),
                              status=422, mode=mode)
        biz = _business(session, request)
        exists = entry_for_day(session, biz.id, parsed) is not None
        if mode == "new" and exists:
            return entry_form(request, session, day=day, day_type=day_type, text=text, status=409, mode=mode,
                              questions=(f"{parsed.isoformat()} is already saved.",),
                              saved_link=f"/days/{parsed.isoformat()}/edit")
        if mode == "correct" and not exists:
            return entry_form(request, session, day=day, day_type=day_type, text=text, status=404, mode="new",
                              questions=(f"{parsed.isoformat()} is not saved yet, so there is nothing to correct.",))
        checked, readback_text = run_entry(session, model, biz.id, parsed, text, day_type=day_type)
        if not checked.ready:
            return entry_form(request, session, day=day, day_type=day_type, text=text,
                              questions=checked.questions, status=422, mode=mode)
        shown = readback_text.splitlines()
        return TEMPLATES.TemplateResponse(
            request, "readback.html",
            {"biz": biz, "heading": shown[0], "lines": shown[1:-1], "day": day, "day_type": day_type,
             "text": text, "mode": mode},
        )

    @app.post("/entry/confirm", response_class=HTMLResponse, response_model=None)
    def entry_confirm(
        request: Request,
        session: SessionDep, owner: OwnerDep,
        day: Annotated[str, Form()],
        day_type: Annotated[str, Form()],
        text: Annotated[str, Form()],
        mode: Annotated[str, Form()] = "new",
    ) -> HTMLResponse | RedirectResponse:
        mode = "correct" if mode == "correct" else "new"
        parsed = parse_day(day)
        if isinstance(parsed, str):
            return entry_form(request, session, day=day, day_type=day_type, text=text, questions=(parsed,),
                              status=422, mode=mode)
        biz = _business(session, request)
        # check again from the text: the read-back page is not trusted to carry the counts
        checked, _ = run_entry(session, model, biz.id, parsed, text, day_type=day_type)
        if not checked.ready:
            return entry_form(request, session, day=day, day_type=day_type, text=text,
                              questions=checked.questions, status=422, mode=mode)
        try:
            if mode == "correct":
                correct_day(session, checked.day)
            else:
                confirm_day(session, checked.day)
        except IntegrityError:
            session.rollback()
            return entry_form(
                request, session, day=day, day_type=day_type, text=text, status=409, mode=mode,
                questions=(f"{parsed.isoformat()} is already saved.",), saved_link=f"/days/{parsed.isoformat()}/edit",
            )
        except LookupError:
            session.rollback()
            return entry_form(request, session, day=day, day_type=day_type, text=text, status=404, mode="new",
                              questions=(f"{parsed.isoformat()} is not saved yet, so there is nothing to correct.",))
        except ValueError as exc:
            session.rollback()
            return entry_form(request, session, day=day, day_type=day_type, text=text, status=422, mode=mode,
                              questions=(str(exc),))
        word = "corrected" if mode == "correct" else "saved"
        return RedirectResponse(f"/today?saved_day={parsed.isoformat()}&word={word}", status_code=303)

    @app.get("/days", response_class=HTMLResponse)
    def days_page(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse:
        biz = _business(session, request)
        saved = list(reversed(entries(session, biz.id)))
        return TEMPLATES.TemplateResponse(
            request, "days.html",
            {"biz": biz, "days": saved, "day_words": DAY_TYPE_WORDS},
        )

    @app.get("/days/{day}/edit", response_class=HTMLResponse)
    def day_edit(request: Request, session: SessionDep, owner: OwnerDep, day: str) -> HTMLResponse:
        biz = _business(session, request)
        try:
            d = date.fromisoformat(day)
        except ValueError:
            d = None
        entry = entry_for_day(session, biz.id, d) if d else None
        if entry is None:
            return entry_form(request, session, day=today().isoformat(), day_type="normal", text="", status=404,
                              questions=(f"{day} is not a saved day.",))
        return entry_form(request, session, day=d.isoformat(), day_type=entry.day_type,
                          text=_entry_text(session, entry.id), mode="correct")

    def product_page(request: Request, session: Session, form: products.ProductForm, *,
                     item_id: int | None, errors: list[str] = (), status: int = 200) -> HTMLResponse:
        return TEMPLATES.TemplateResponse(
            request, "product.html",
            {"biz": _business(session, request), "form": form, "item_id": item_id, "errors": errors},
            status_code=status,
        )

    @app.get("/products", response_class=HTMLResponse)
    def products_page(request: Request, session: SessionDep, owner: OwnerDep, saved: str | None = None) -> HTMLResponse:
        biz = _business(session, request)
        rows = []
        for it in products.all_items(session, biz.id):
            price, cost = paise_to_rupees(it.price_paise), paise_to_rupees(it.unit_cost_paise)
            rows.append({"item": it, "price": format_rupees(price), "cost": format_rupees(cost),
                         "margin": format_rupees(price - cost), "losing": price < cost})
        return TEMPLATES.TemplateResponse(
            request, "products.html",
            {"biz": biz, "active": [r for r in rows if r["item"].active],
             "retired": [r for r in rows if not r["item"].active], "saved": saved},
        )

    @app.get("/products/new", response_class=HTMLResponse)
    def product_new(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse:
        return product_page(request, session, products.ProductForm(), item_id=None)

    @app.get("/products/{item_id}", response_class=HTMLResponse, response_model=None)
    def product_edit(request: Request, session: SessionDep, owner: OwnerDep, item_id: int) -> HTMLResponse | RedirectResponse:
        biz = _business(session, request)
        it = session.get(Item, item_id)
        if it is None or it.business_id != biz.id:
            return RedirectResponse("/products", status_code=303)
        return product_page(request, session, products.ProductForm.from_item(it), item_id=item_id)

    @app.post("/products/save", response_model=None)
    async def product_save(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse | RedirectResponse:
        biz = _business(session, request)
        fields = {k: str(v) for k, v in (await request.form()).items()}
        raw_id = fields.get("item_id", "")
        item_id = int(raw_id) if raw_id.isdigit() else None
        form = products.ProductForm.from_fields(fields)
        errors = products.validate(session, biz.id, form, item_id=item_id)
        if errors:
            return product_page(request, session, form, item_id=item_id, errors=errors, status=422)
        try:
            it = products.save(session, biz.id, form, item_id=item_id)
        except LookupError:
            session.rollback()
            return RedirectResponse("/products", status_code=303)
        return RedirectResponse(f"/products?saved={it.name}", status_code=303)

    @app.post("/products/{item_id}/active")
    def product_active(request: Request, session: SessionDep, owner: OwnerDep, item_id: int, active: Annotated[str, Form()]) -> RedirectResponse:
        biz = _business(session, request)
        try:
            products.set_active(session, biz.id, item_id, active == "1")
        except LookupError:
            session.rollback()
        return RedirectResponse("/products", status_code=303)

    # ---- sign-up, sign-in, sign-out --------------------------------------------------

    def set_cookie(resp: Response, token: str) -> None:
        resp.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True,
                        samesite="lax", secure=settings.secure_cookies)

    @app.get("/signup", response_class=HTMLResponse)
    def signup_page(request: Request, lang: str | None = None, deleted: str = "") -> HTMLResponse:
        form = auth.SignUp(language=i18n.pick(lang, page_language(request)))
        return public_page(request, "signup.html",
                           {"form": form, "errors": [], "need_invite": settings.invite_code is not None,
                            "deleted": deleted == "1"}, lang=lang)

    @app.post("/signup", response_model=None)
    def signup(
        request: Request,
        session: SessionDep,
        name: Annotated[str, Form()] = "",
        email: Annotated[str, Form()] = "",
        password: Annotated[str, Form()] = "",
        language: Annotated[str, Form()] = "en",
        business_name: Annotated[str, Form()] = "",
        sample: Annotated[str, Form()] = "",
        consent: Annotated[str, Form()] = "",
        invite: Annotated[str, Form()] = "",
    ) -> HTMLResponse | RedirectResponse:
        f = auth.SignUp(name=name, email=email.strip().lower(), password=password, language=language,
                        business_name=business_name, sample=sample == "on", consent=consent == "on")
        t = i18n.TEXT[page_language(request)]
        address = security.client_address(request)
        shown = auth.SignUp(**{**f.__dict__, "password": ""})  # never send the password back
        if signup_by_address.blocked(address):
            return public_page(request, "signup.html",
                               {"form": shown, "errors": [t["too_many"]],
                                "need_invite": settings.invite_code is not None}, status=429)
        if settings.invite_code is not None and not hmac.compare_digest(invite.strip().encode(), settings.invite_code.encode()):
            errors = [t["invite_wrong"]]  # nothing else is checked, so the form cannot be used to test which emails have accounts
        else:
            errors = i18n.errors_in(page_language(request), auth.check_sign_up(session, f))
        if errors:
            signup_by_address.fail(address)
            return public_page(request, "signup.html",
                               {"form": shown, "errors": errors,
                                "need_invite": settings.invite_code is not None}, status=422)
        biz_id = seed_sample(session, load_diary()) if f.sample else None
        owner = auth.create_owner(session, f, business_id=biz_id)
        resp = RedirectResponse("/diagnostic", status_code=303)
        set_cookie(resp, auth.start_session(session, owner))
        return resp

    @app.get("/login", response_class=HTMLResponse)
    def login_page(request: Request, lang: str | None = None) -> HTMLResponse:
        return public_page(request, "login.html", {"email": "", "error": None}, lang=lang)

    @app.post("/login", response_model=None)
    def login(
        request: Request,
        session: SessionDep,
        email: Annotated[str, Form()] = "",
        password: Annotated[str, Form()] = "",
    ) -> HTMLResponse | RedirectResponse:
        t = i18n.TEXT[page_language(request)]
        keys = (f"email:{email.strip().lower()}", f"address:{security.client_address(request)}")
        if login_by_email.blocked(keys[0]) or login_by_address.blocked(keys[1]):
            return public_page(request, "login.html", {"email": email, "error": t["too_many"]}, status=429)
        owner = auth.authenticate(session, email, password)
        if owner is None:
            login_by_email.fail(keys[0])
            login_by_address.fail(keys[1])
            return public_page(request, "login.html", {"email": email, "error": t["bad_login"]}, status=401)
        login_by_email.clear(keys[0])
        resp = RedirectResponse("/", status_code=303)
        set_cookie(resp, auth.start_session(session, owner))
        return resp

    @app.post("/logout")
    def logout(request: Request, session: SessionDep) -> RedirectResponse:
        auth.end_session(session, request.cookies.get(auth.COOKIE))
        resp = RedirectResponse("/login", status_code=303)
        resp.delete_cookie(auth.COOKIE)
        return resp

    # ---- diagnostic test, skills, course, lectures ------------------------------------

    def words(request: Request) -> dict:
        """The signed-in owner's language and page wording, for templates."""
        language = i18n.pick(request.state.owner.language)
        return {"lang": language, "t": i18n.TEXT[language]}

    def business_fields(form: personalize.ProfileForm, bad: list[str]) -> dict:
        return {"form": form, "bad": bad, "sectors": personalize.sectors(),
                "limits": {"product": personalize.MAX_PRODUCT, "vision": personalize.MAX_VISION}}

    def diagnostic_form(request: Request, session: Session, answers: dict[str, str], missing: list[str],
                        form: personalize.ProfileForm, bad: list[str], status: int = 200) -> HTMLResponse:
        w = words(request)
        return TEMPLATES.TemplateResponse(
            request, "diagnostic.html",
            {"biz": _business(session, request), "test": learning.diagnostic_in(w["lang"]), "answers": answers,
             "missing": missing, **business_fields(form, bad), **w}, status_code=status)

    @app.get("/diagnostic", response_class=HTMLResponse)
    def diagnostic_page(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse:
        known = personalize.ProfileForm.from_row(personalize.profile(session, owner.id))
        return diagnostic_form(request, session, {}, [], known, [])

    @app.post("/diagnostic", response_model=None)
    async def diagnostic_submit(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse | RedirectResponse:
        answers = {k: str(v) for k, v in (await request.form()).items()}
        results, missing = learning.score(answers)
        level, unplaced = learning.business_level(answers)
        form = personalize.ProfileForm.from_fields(answers)
        bad = personalize.check(form)
        missing = unplaced + missing
        if missing or bad or level is None:
            return diagnostic_form(request, session, answers, missing, form, bad, status=422)
        personalize.save(session, owner.id, form)
        learning.record_diagnostic(session, owner.id, results)
        learning.record_placement(session, owner.id, level, results, answers)
        return RedirectResponse("/level", status_code=303)

    @app.get("/business", response_class=HTMLResponse)
    def business_page(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse:
        form = personalize.ProfileForm.from_row(personalize.profile(session, owner.id))
        return TEMPLATES.TemplateResponse(
            request, "business.html",
            {"biz": _business(session, request), **business_fields(form, []), **words(request)})

    @app.post("/business", response_model=None)
    async def business_save(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse | RedirectResponse:
        form = personalize.ProfileForm.from_fields({k: str(v) for k, v in (await request.form()).items()})
        bad = personalize.check(form)
        if bad:
            return TEMPLATES.TemplateResponse(
                request, "business.html",
                {"biz": _business(session, request), **business_fields(form, bad), **words(request)}, status_code=422)
        personalize.save(session, owner.id, form)
        return RedirectResponse("/learn", status_code=303)

    def course_plan(session: Session, owner: Owner) -> tuple[Placement, BusinessProfile, learning.Plan]:
        """What the course pages need. Sends the owner to the test, or to the business questions, when missing."""
        placed = learning.placement(session, owner.id)
        if placed is None:
            raise CourseSetupNeeded("/diagnostic")
        profile = personalize.profile(session, owner.id)
        if profile is None:
            raise CourseSetupNeeded("/business")
        return placed, profile, learning.recommend(
            learning.current_skills(session, owner.id), learning.progress(session, owner.id), placed.course_level)

    @app.get("/level", response_class=HTMLResponse)
    def level_page(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse:
        placed, profile, plan = course_plan(session, owner)
        w = words(request)
        levels = learning.levels_in(w["lang"])
        return TEMPLATES.TemplateResponse(
            request, "level.html",
            {"biz": _business(session, request), "placed": placed, "levels": levels, "profile": profile,
             "tags": [learning.text_in(lv["tag"], w["lang"]) for lv in learning.course()["levels"]],
             "business": levels[placed.business_level - 1], "recommended": levels[placed.course_level - 1],
             "start": f"/learn/{plan.start_module}" if plan.start_module else "/learn", **w})

    @app.get("/learn", response_class=HTMLResponse)
    def learn(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse:
        placed, profile, plan = course_plan(session, owner)
        w = words(request)
        return TEMPLATES.TemplateResponse(
            request, "learn.html",
            {"biz": _business(session, request), "plan": plan, "course": learning.course(), "placed": placed,
             "s": journey.summary(session, owner.id, plan, today(), w["lang"]), "icons": journey.MODULE_ICONS,
             "profile": profile, "dream": personalize.slots(profile, w["lang"])["dream"],
             "tx": lambda pair: learning.text_in(pair, w["lang"]), **w})

    def open_module(session: Session, owner: Owner, module_id: str) -> tuple[dict, dict, BusinessProfile, str]:
        """(level, module, profile, status) for a module this owner may open; otherwise back to the course."""
        _, profile, plan = course_plan(session, owner)
        found = learning.module(module_id)
        if found is None or plan.status(module_id) == "locked":
            raise CourseSetupNeeded("/learn")
        return *found, profile, plan.status(module_id)

    @app.get("/learn/{module_id}", response_class=HTMLResponse)
    def lecture(request: Request, session: SessionDep, owner: OwnerDep, module_id: str) -> HTMLResponse:
        level, mod, profile, status = open_module(session, owner, module_id)
        learning.mark(session, owner.id, module_id, "reading")
        journey.mark_active(session, owner.id, today())
        w = words(request)
        shown = personalize.lesson(mod, profile, w["lang"])
        examples = [s["example"] for s in shown["sections"]]
        fixed = "\n\n".join(examples)
        written = personalized_example(
            session, writer, owner_id=owner.id, purpose=f"example:{module_id}",
            facts=personalize.model_facts(profile, w["lang"]), fixed=fixed,
            allowed={n: n for n in numbers_in(fixed)}, language=w["lang"])
        parts = [x.strip() for x in written.text.split("\n\n") if x.strip()]
        by_model = written.source == "model" and len(parts) == len(examples)
        if by_model:
            for section, example in zip(shown["sections"], parts):
                section["example"] = example
        recorded = None
        if mod.get("skill"):
            biz = _business(session, request)
            facts = simulation.stall_facts(day_records(session, biz.id), _labels(session, biz.id))
            if not facts.from_sample:
                recorded = simulation.example_facts(mod["skill"], facts)[0]
        return TEMPLATES.TemplateResponse(
            request, "lecture.html",
            {"biz": _business(session, request), "level_title": learning.text_in(level["title"], w["lang"]),
             "module": shown, "extra": journey.resources(
                 personalize.sectors()["kinds"][profile.kind]["sector"], w["lang"], module_id=module_id),
             "by_model": by_model, "recorded": recorded, "status": status, "profile": profile,
             "figures": personalize.figures(profile).source, "draft": learning.course()["draft"],
             "draft_note": learning.text_in(learning.course()["note"], w["lang"]), **w})

    @app.post("/learn/{module_id}/read")
    def lecture_read(request: Request, session: SessionDep, owner: OwnerDep, module_id: str) -> RedirectResponse:
        open_module(session, owner, module_id)
        learning.mark(session, owner.id, module_id, "read")
        return RedirectResponse(f"/learn/{module_id}/test", status_code=303)

    @app.get("/learn/{module_id}/test", response_class=HTMLResponse)
    def test_page(request: Request, session: SessionDep, owner: OwnerDep, module_id: str) -> HTMLResponse:
        _, mod, profile, _ = open_module(session, owner, module_id)
        w = words(request)
        questions = personalize.build_test(mod, profile, w["lang"], secrets.randbelow(2**31))
        attempt = TestAttempt(owner_id=owner.id, module_id=module_id,
                              questions_json=json.dumps(personalize.to_json(questions), ensure_ascii=False),
                              total=len(questions))
        session.add(attempt)
        session.commit()
        session.refresh(attempt)
        return TEMPLATES.TemplateResponse(
            request, "test.html",
            {"biz": _business(session, request), "module_id": module_id, "title": learning.text_in(mod["title"], w["lang"]),
             "attempt": attempt, "questions": questions, "profile": profile,
             "need": personalize.need_right(len(questions), simulation.PASS_SHARE), **w})

    @app.post("/learn/{module_id}/test/{attempt_id}", response_model=None)
    async def test_submit(request: Request, session: SessionDep, owner: OwnerDep, module_id: str,
                          attempt_id: int) -> HTMLResponse | RedirectResponse:
        attempt = session.get(TestAttempt, attempt_id)
        _, mod, _, _ = open_module(session, owner, module_id)
        if attempt is None or attempt.owner_id != owner.id or attempt.module_id != module_id:
            return RedirectResponse("/learn", status_code=303)
        questions = json.loads(attempt.questions_json)
        wrong: list[int] = []
        if attempt.answered_at is None:
            answers = {k: str(v) for k, v in (await request.form()).items()}
            right, weak, wrong = simulation.grade(questions, answers)
            attempt.right, attempt.passed = right, simulation.passed(right, len(questions))
            attempt.weak_topics_json = json.dumps(weak, ensure_ascii=False)
            attempt.answered_at = datetime.now(timezone.utc)
            session.add(attempt)
            if mod.get("skill"):
                session.add(SkillEvidence(
                    owner_id=owner.id, skill=mod["skill"], state="shown" if attempt.passed else "practising",
                    source="module_test",
                    detail=f"{right} of {len(questions)} right in the {mod['title'][0].lower()} test"))
            session.commit()
            journey.mark_active(session, owner.id, today())
            if attempt.passed:
                learning.mark(session, owner.id, module_id, "passed")
        # a resubmitted form shows the first result; it is not graded twice
        w = words(request)
        _, _, plan = course_plan(session, owner)
        return TEMPLATES.TemplateResponse(
            request, "test_result.html",
            {"biz": _business(session, request), "module_id": module_id, "title": learning.text_in(mod["title"], w["lang"]),
             "attempt": attempt, "questions": questions, "wrong": wrong, "weak": json.loads(attempt.weak_topics_json),
             "next": f"/learn/{plan.start_module}" if plan.start_module else None, **w})

    @app.get("/skills", response_class=HTMLResponse)
    def skills_page(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse:
        return TEMPLATES.TemplateResponse(
            request, "skills.html",
            {"biz": _business(session, request), "skills": learning.current_skills(session, owner.id),
             "skill_titles": learning.diagnostic()["skills"], "state_words": learning.STATE_WORDS,
             "owner": owner})

    @app.post("/skills")
    def skills_correct(request: Request, session: SessionDep, owner: OwnerDep,
                       skill: Annotated[str, Form()], state: Annotated[str, Form()]) -> RedirectResponse:
        try:
            learning.correct_skill(session, owner.id, skill, state)
        except ValueError:
            session.rollback()
        return RedirectResponse("/skills", status_code=303)

    @app.post("/language")
    def set_language(request: Request, session: SessionDep, owner: OwnerDep,
                     language: Annotated[str, Form()],
                     next: Annotated[str, Form()] = "/skills") -> RedirectResponse:
        if language in ("en", "hi"):
            owner.language = language
            session.add(owner)
            session.commit()
        # only known pages: a form must not be able to send the owner to another site
        return RedirectResponse(next if next in ("/skills", "/diagnostic", "/business", "/learn", "/settings") else "/skills", status_code=303)

    academy.add_routes(app, TEMPLATES, get_session=get_session, current_owner=current_owner, words=words, business=_business)

    return app
