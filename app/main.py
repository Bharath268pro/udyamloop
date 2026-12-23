"""Owner-facing pages: sign-in, the learning flow, today's card, entering a day and products.

Server-rendered HTML forms. The only JavaScript reads a lecture aloud. Every page except
sign-up and sign-in needs a signed-in owner, and shows only that owner's business.
Prototype: no password reset by email and no rate limiting; do not put it on the internet as it is.

Run:  uv run uvicorn app.main:create_app --factory --port 8000
"""

# No "from __future__ import annotations": FastAPI must see the real types of the
# dependencies defined inside create_app.

import json
import secrets
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Callable, Iterator

from fastapi import Depends, FastAPI, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import auth, learning, products, simulation
from app.capture import DAY_TYPE_WORDS, confirm_day, correct_day, run_entry
from app.calc import format_rupees
from app.cards import Card, make_card
from app.config import Settings, load_settings
from app.models import ExtractionModel, StandInModel
from app.outcome import OutcomeView, outcome, outcome_view
from app.recommend import purchase_findings
from app.records import (
    Business, Item, Owner, SkillEvidence, TestAttempt, acted_plans, choice_for_day, day_records, entries, entry_for_day, lines_for_entry, make_engine,
    paise_to_rupees, record_choice, seed_sample,
)
from app.sample import load_diary
from app.writer import Writer, default_writer, personalized_example

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))
ERROR_WORDS = {
    "changed": "The advice changed since the page loaded. Please look at it again.",
    "number": "Please type a whole number, such as 12.",
    "decision": "That answer was not understood. Please press one of the buttons.",
    "already": "You already answered for tomorrow.",
}
DECISION_WORDS = {
    "accept": "you will buy {qty}",
    "change": "you will buy {qty}",
    "postpone": "not tomorrow",
    "reject": "you said no",
}


class LoginRequired(Exception):
    """Raised by the sign-in check; answered with a redirect to /login."""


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
) -> FastAPI:
    settings = settings or load_settings()
    engine = engine or make_engine(settings.database_url)
    model = model or StandInModel()
    writer = writer or default_writer()

    app = FastAPI(title="UdyamLoop prototype", docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(LoginRequired)
    async def _to_login(request: Request, exc: LoginRequired) -> RedirectResponse:
        return RedirectResponse("/login", status_code=303)

    def get_session() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    SessionDep = Annotated[Session, Depends(get_session)]

    def current_owner(request: Request, session: SessionDep) -> Owner:
        owner = auth.owner_for_token(session, request.cookies.get(auth.COOKIE))
        if owner is None:
            raise LoginRequired()
        request.state.owner = owner
        return owner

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

    @app.get("/", response_class=HTMLResponse)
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
        back = f"/?day_type={day_type}"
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
        return RedirectResponse(f"/?saved_day={parsed.isoformat()}&word={word}", status_code=303)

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
    def signup_page(request: Request) -> HTMLResponse:
        return TEMPLATES.TemplateResponse(request, "signup.html", {"form": auth.SignUp(), "errors": []})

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
    ) -> HTMLResponse | RedirectResponse:
        f = auth.SignUp(name=name, email=email.strip().lower(), password=password, language=language,
                        business_name=business_name, sample=sample == "on", consent=consent == "on")
        errors = auth.check_sign_up(session, f)
        if errors:
            shown = auth.SignUp(**{**f.__dict__, "password": ""})  # never send the password back
            return TEMPLATES.TemplateResponse(request, "signup.html", {"form": shown, "errors": errors},
                                              status_code=422)
        biz_id = seed_sample(session, load_diary()) if f.sample else None
        owner = auth.create_owner(session, f, business_id=biz_id)
        resp = RedirectResponse("/diagnostic", status_code=303)
        set_cookie(resp, auth.start_session(session, owner))
        return resp

    @app.get("/login", response_class=HTMLResponse)
    def login_page(request: Request) -> HTMLResponse:
        return TEMPLATES.TemplateResponse(request, "login.html", {"email": "", "error": None})

    @app.post("/login", response_model=None)
    def login(
        request: Request,
        session: SessionDep,
        email: Annotated[str, Form()] = "",
        password: Annotated[str, Form()] = "",
    ) -> HTMLResponse | RedirectResponse:
        owner = auth.authenticate(session, email, password)
        if owner is None:
            return TEMPLATES.TemplateResponse(
                request, "login.html", {"email": email, "error": "That email and password do not match."},
                status_code=401)
        resp = RedirectResponse("/learn", status_code=303)
        set_cookie(resp, auth.start_session(session, owner))
        return resp

    @app.post("/logout")
    def logout(request: Request, session: SessionDep) -> RedirectResponse:
        auth.end_session(session, request.cookies.get(auth.COOKIE))
        resp = RedirectResponse("/login", status_code=303)
        resp.delete_cookie(auth.COOKIE)
        return resp

    # ---- diagnostic test, skills, course, lectures ------------------------------------

    @app.get("/diagnostic", response_class=HTMLResponse)
    def diagnostic_page(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse:
        return TEMPLATES.TemplateResponse(
            request, "diagnostic.html",
            {"biz": _business(session, request), "test": learning.diagnostic(), "answers": {}, "missing": []})

    @app.post("/diagnostic", response_model=None)
    async def diagnostic_submit(request: Request, session: SessionDep, owner: OwnerDep) -> HTMLResponse | RedirectResponse:
        answers = {k: str(v) for k, v in (await request.form()).items()}
        results, missing = learning.score(answers)
        if missing:
            return TEMPLATES.TemplateResponse(
                request, "diagnostic.html",
                {"biz": _business(session, request), "test": learning.diagnostic(), "answers": answers,
                 "missing": missing}, status_code=422)
        learning.record_diagnostic(session, owner.id, results)
        return RedirectResponse("/learn?tested=1", status_code=303)

    @app.get("/learn", response_model=None)
    def learn(request: Request, session: SessionDep, owner: OwnerDep, tested: str = "") -> HTMLResponse | RedirectResponse:
        skills = learning.current_skills(session, owner.id)
        if not skills:
            return RedirectResponse("/diagnostic", status_code=303)
        plan = learning.recommend(skills, learning.progress(session, owner.id))
        return TEMPLATES.TemplateResponse(
            request, "learn.html",
            {"biz": _business(session, request), "owner": owner, "plan": plan, "course": learning.course(),
             "skills": skills, "skill_titles": learning.diagnostic()["skills"], "state_words": learning.STATE_WORDS,
             "tested": tested == "1"})

    @app.get("/learn/{module_id}", response_model=None)
    def lecture(request: Request, session: SessionDep, owner: OwnerDep, module_id: str) -> HTMLResponse | RedirectResponse:
        found = learning.module(module_id)
        if found is None or not found[0]["written"]:
            return RedirectResponse("/learn", status_code=303)
        level, mod = found
        plan = learning.recommend(learning.current_skills(session, owner.id), learning.progress(session, owner.id))
        status = next(v.status for _, views in plan.levels for v in views if v.id == module_id)
        if status == "locked":
            return RedirectResponse("/learn", status_code=303)
        learning.mark(session, owner.id, module_id, "reading")
        paragraphs = mod["lecture"].get(owner.language) or mod["lecture"]["en"]
        shown_language = owner.language if mod["lecture"].get(owner.language) else "en"
        biz = _business(session, request)
        facts = simulation.stall_facts(day_records(session, biz.id), _labels(session, biz.id))
        fixed, allowed = simulation.example_facts(mod["skill"], facts)
        example = personalized_example(
            session, writer, owner_id=owner.id, purpose=f"example:{module_id}",
            facts=simulation.facts_summary(mod["skill"], facts), fixed=fixed, allowed=allowed,
            language=owner.language)
        return TEMPLATES.TemplateResponse(
            request, "lecture.html",
            {"biz": biz, "level": level, "module": mod, "paragraphs": paragraphs,
             "language": shown_language, "missing_language": shown_language != owner.language,
             "draft": learning.course().get("draft", False), "example": example,
             "from_sample": facts.from_sample, "status": status})

    @app.post("/learn/{module_id}/read")
    def lecture_read(request: Request, session: SessionDep, owner: OwnerDep, module_id: str) -> RedirectResponse:
        found = learning.module(module_id)
        if found is None or not found[0]["written"]:
            return RedirectResponse("/learn", status_code=303)
        learning.mark(session, owner.id, module_id, "read")
        return RedirectResponse(f"/learn/{module_id}/test", status_code=303)

    def open_module(session: Session, owner: Owner, module_id: str) -> dict | None:
        """The module if it is written and not locked for this owner."""
        found = learning.module(module_id)
        if found is None or not found[0]["written"]:
            return None
        plan = learning.recommend(learning.current_skills(session, owner.id), learning.progress(session, owner.id))
        status = next(v.status for _, views in plan.levels for v in views if v.id == module_id)
        return None if status == "locked" else found[1]

    @app.get("/learn/{module_id}/test", response_model=None)
    def test_page(request: Request, session: SessionDep, owner: OwnerDep, module_id: str) -> HTMLResponse | RedirectResponse:
        mod = open_module(session, owner, module_id)
        if mod is None:
            return RedirectResponse("/learn", status_code=303)
        biz = _business(session, request)
        facts = simulation.stall_facts(day_records(session, biz.id), _labels(session, biz.id))
        questions = simulation.build_test(mod["skill"], facts, secrets.randbelow(2**31))
        attempt = TestAttempt(owner_id=owner.id, module_id=module_id, from_sample=facts.from_sample,
                              questions_json=json.dumps(simulation.to_json(questions), ensure_ascii=False, default=str),
                              total=len(questions))
        session.add(attempt)
        session.commit()
        session.refresh(attempt)
        return TEMPLATES.TemplateResponse(
            request, "test.html",
            {"biz": biz, "module": mod, "attempt": attempt, "questions": questions, "from_sample": facts.from_sample,
             "need": int((simulation.PASS_SHARE * len(questions)).to_integral_value(rounding="ROUND_CEILING"))})

    @app.post("/learn/{module_id}/test/{attempt_id}", response_model=None)
    async def test_submit(request: Request, session: SessionDep, owner: OwnerDep, module_id: str,
                          attempt_id: int) -> HTMLResponse | RedirectResponse:
        attempt = session.get(TestAttempt, attempt_id)
        mod = open_module(session, owner, module_id)
        if attempt is None or attempt.owner_id != owner.id or attempt.module_id != module_id or mod is None:
            return RedirectResponse("/learn", status_code=303)
        questions = json.loads(attempt.questions_json)
        if attempt.answered_at is None:
            answers = {k: str(v) for k, v in (await request.form()).items()}
            right, weak, wrong = simulation.grade(questions, answers)
            attempt.right, attempt.passed = right, simulation.passed(right, len(questions))
            attempt.weak_topics_json = json.dumps(weak)
            attempt.answered_at = datetime.now(timezone.utc)
            session.add(attempt)
            session.add(SkillEvidence(
                owner_id=owner.id, skill=mod["skill"], state="shown" if attempt.passed else "practising",
                source="module_test", detail=f"{right} of {len(questions)} right in the {mod['title'].lower()} test"))
            session.commit()
            if attempt.passed:
                learning.mark(session, owner.id, module_id, "passed")
        else:  # a resubmitted form shows the first result; it is not graded twice
            answers = {}
            wrong = []
        weak = json.loads(attempt.weak_topics_json)
        return TEMPLATES.TemplateResponse(
            request, "test_result.html",
            {"biz": _business(session, request), "module": mod, "attempt": attempt, "questions": questions,
             "wrong": wrong, "weak": [simulation.TOPICS[t] for t in weak]})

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
                     language: Annotated[str, Form()]) -> RedirectResponse:
        if language in ("en", "hi"):
            owner.language = language
            session.add(owner)
            session.commit()
        return RedirectResponse("/skills", status_code=303)

    return app
