"""Owner-facing pages: today's card, entering a day, the read-back, and the owner's choice.

Server-rendered HTML forms, no JavaScript, so the pages work on any phone browser.
Single stall, no login: this is a local prototype, not something to put on the internet.

Run:  uv run uvicorn app.main:create_app --factory --port 8000
"""

# No "from __future__ import annotations": FastAPI must see the real types of the
# dependencies defined inside create_app.

from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Callable, Iterator

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.capture import DAY_TYPE_WORDS, confirm_day, run_entry
from app.cards import Card, make_card
from app.config import Settings, load_settings
from app.models import ExtractionModel, StandInModel
from app.recommend import purchase_findings
from app.records import Business, Item, choice_for_day, day_records, entries, make_engine, record_choice, seed_sample
from app.sample import load_diary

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


def _business(session: Session) -> Business:
    biz = session.exec(select(Business).order_by(Business.id)).first()
    if biz is None:
        raise RuntimeError("no business in the database; set UDYAMLOOP_SEED_SAMPLE=1 or add one")
    return biz


def _labels(session: Session, business_id: int) -> dict[str, str]:
    items = session.exec(select(Item).where(Item.business_id == business_id)).all()
    return {it.name: (it.label_en or it.name) for it in items}


def _card(session: Session, biz: Business, day_type: str) -> Card:
    findings = purchase_findings(day_records(session, biz.id), day_type)
    return make_card(findings, _labels(session, biz.id), day_type)


def _day_type(value: str) -> str:
    return value if value in DAY_TYPE_WORDS else "normal"


def create_app(
    settings: Settings | None = None,
    *,
    engine: Engine | None = None,
    today: Callable[[], date] = date.today,
    model: ExtractionModel | None = None,
) -> FastAPI:
    settings = settings or load_settings()
    engine = engine or make_engine(settings.database_url)
    model = model or StandInModel()

    with Session(engine) as s:
        if s.exec(select(Business)).first() is None and settings.seed_sample:
            seed_sample(s, load_diary())
            s.commit()

    app = FastAPI(title="UdyamLoop prototype", docs_url=None, redoc_url=None, openapi_url=None)

    def get_session() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    SessionDep = Annotated[Session, Depends(get_session)]

    def entry_form(request: Request, session: Session, *, day: str, day_type: str, text: str,
                   questions: tuple[str, ...] = (), status: int = 200) -> HTMLResponse:
        biz = _business(session)
        return TEMPLATES.TemplateResponse(
            request, "entry.html",
            {"biz": biz, "day": day, "day_type": day_type, "day_types": DAY_TYPE_WORDS, "text": text,
             "questions": questions, "items": sorted(_labels(session, biz.id).items()),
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
    def home(request: Request, session: SessionDep, day_type: str = "normal",
             saved_day: str | None = None, error: str | None = None) -> HTMLResponse:
        biz = _business(session)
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
             "saved_day": saved_day, "error": ERROR_WORDS.get(error or "", None)},
        )

    @app.post("/choice")
    def choose(
        request: Request,
        session: SessionDep,
        day_type: Annotated[str, Form()],
        item: Annotated[str, Form()],
        kind: Annotated[str, Form()],
        decision: Annotated[str, Form()],
        chosen_qty: Annotated[str, Form()] = "",
        reason: Annotated[str, Form()] = "",
    ) -> RedirectResponse:
        biz = _business(session)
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
    def entry_page(request: Request, session: SessionDep) -> HTMLResponse:
        return entry_form(request, session, day=today().isoformat(), day_type="normal", text="")

    @app.post("/entry", response_class=HTMLResponse)
    def entry_check(
        request: Request,
        session: SessionDep,
        day: Annotated[str, Form()],
        day_type: Annotated[str, Form()],
        text: Annotated[str, Form()] = "",
        action: Annotated[str, Form()] = "check",
    ) -> HTMLResponse:
        if action == "edit":
            return entry_form(request, session, day=day, day_type=day_type, text=text)
        parsed = parse_day(day)
        if isinstance(parsed, str):
            return entry_form(request, session, day=day, day_type=day_type, text=text, questions=(parsed,), status=422)
        biz = _business(session)
        checked, readback_text = run_entry(session, model, biz.id, parsed, text, day_type=day_type)
        if not checked.ready:
            return entry_form(request, session, day=day, day_type=day_type, text=text,
                              questions=checked.questions, status=422)
        shown = readback_text.splitlines()
        return TEMPLATES.TemplateResponse(
            request, "readback.html",
            {"biz": biz, "heading": shown[0], "lines": shown[1:-1], "day": day, "day_type": day_type, "text": text},
        )

    @app.post("/entry/confirm", response_class=HTMLResponse, response_model=None)
    def entry_confirm(
        request: Request,
        session: SessionDep,
        day: Annotated[str, Form()],
        day_type: Annotated[str, Form()],
        text: Annotated[str, Form()],
    ) -> HTMLResponse | RedirectResponse:
        parsed = parse_day(day)
        if isinstance(parsed, str):
            return entry_form(request, session, day=day, day_type=day_type, text=text, questions=(parsed,), status=422)
        biz = _business(session)
        # check again from the text: the read-back page is not trusted to carry the counts
        checked, _ = run_entry(session, model, biz.id, parsed, text, day_type=day_type)
        if not checked.ready:
            return entry_form(request, session, day=day, day_type=day_type, text=text,
                              questions=checked.questions, status=422)
        try:
            confirm_day(session, checked.day)
        except IntegrityError:
            session.rollback()
            return entry_form(
                request, session, day=day, day_type=day_type, text=text, status=409,
                questions=(f"{parsed.isoformat()} is already saved. Changing a saved day is not built yet.",),
            )
        return RedirectResponse(f"/?saved_day={parsed.isoformat()}", status_code=303)

    return app
