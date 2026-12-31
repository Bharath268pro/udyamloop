"""The Entrepreneurship Academy: 15 modules in 3 levels, opened one at a time.

A module opens when its file ``data/academy/moduleNN.json`` and its simulation exist; until
then its page shows the plan from ``programme.json``. Content is English first: it is
reviewed before translation, as the programme's language rules say.
"""

from __future__ import annotations

import json
import random
import secrets
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Annotated, Any, Callable

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, select

from app import simlab
from app.personalize import rupees
from app.records import AcademyRun, AcademyWork, Owner
from app.simlab import ACADEMY_DIR

PASS_PERCENT = 70
MAX_TEXT = 3000
WRITTEN = ("short", "application", "scenario")
SCORE_NAMES = {"overall": "Overall", "decision": "Decision-making", "financial": "Financial performance",
               "operations": "Operations", "customers": "Customer satisfaction", "risk": "Risk management",
               "strategy": "Strategic thinking"}


@lru_cache(maxsize=1)
def programme() -> dict:
    return json.loads((ACADEMY_DIR / "programme.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def module(n: int) -> dict | None:
    path = ACADEMY_DIR / f"module{n:02d}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() and simlab.scenario(n) else None


def questions(n: int, seed: str) -> list[dict]:
    """The multiple-choice test with options in a repeatable shuffled order. In the file the right one is first."""
    out = []
    for i, q in enumerate(module(n)["assessment"]["mcq"]):
        shown = list(q["o"])
        random.Random(f"{seed}:{i}").shuffle(shown)
        out.append({**q, "o": shown, "answer": shown.index(q["o"][0])})
    return out


# ---- saved work -----------------------------------------------------------------------------

def load(session: Session, owner_id: int, n: int, kind: str) -> Any:
    row = session.exec(select(AcademyWork).where(AcademyWork.owner_id == owner_id, AcademyWork.module == n,
                                                 AcademyWork.kind == kind)).first()
    return json.loads(row.data_json) if row else None


def store(session: Session, owner_id: int, n: int, kind: str, data: Any) -> None:
    row = session.exec(select(AcademyWork).where(AcademyWork.owner_id == owner_id, AcademyWork.module == n,
                                                 AcademyWork.kind == kind)).first()
    row = row or AcademyWork(owner_id=owner_id, module=n, kind=kind, data_json="")
    row.data_json, row.updated_at = json.dumps(data, ensure_ascii=False), datetime.now(timezone.utc)
    session.add(row)
    session.commit()


def runs(session: Session, owner_id: int, n: int) -> list[dict]:
    """Finished plays, newest first, with their scores for comparison."""
    rows = session.exec(select(AcademyRun).where(AcademyRun.owner_id == owner_id, AcademyRun.module == n)
                        .where(AcademyRun.finished_at.is_not(None)).order_by(AcademyRun.id.desc())).all()
    sc = simlab.scenario(n)
    return [{"id": r.id, "difficulty": r.difficulty, "run": (run := json.loads(r.run_json)),
             "scores": simlab.scores(sc, run), "outcome": simlab.outcome(sc, run)} for r in rows]


def progress(session: Session, owner_id: int, n: int) -> dict:
    """The five things a module needs, and whether each is done."""
    m = module(n)
    read, test = load(session, owner_id, n, "lessons") or [], load(session, owner_id, n, "test")
    steps = {"lessons": len(read) >= len(m["lessons"]), "simulation": bool(runs(session, owner_id, n)),
             "test": bool(test and test["percent"] >= PASS_PERCENT), "written": bool(load(session, owner_id, n, "written")),
             "portfolio": bool(load(session, owner_id, n, "portfolio"))}
    return {"steps": steps, "read": read, "best": test and test["percent"], "done": all(steps.values()),
            "percent": round(100 * sum(steps.values()) / len(steps))}


def affordable_loss(saved: dict[str, str]) -> Decimal | None:
    """Savings less reserve less known payments, when all three are proper amounts."""
    try:
        values = [Decimal((saved.get(k) or "").replace(",", "").replace("₹", "").strip()) for k in ("savings", "reserve", "payments")]
    except InvalidOperation:
        return None
    if not all(v.is_finite() and 0 <= v < 10**9 for v in values):
        return None
    return values[0] - values[1] - values[2]


# ---- pages --------------------------------------------------------------------------------------

def add_routes(app: FastAPI, templates: Jinja2Templates, *, get_session: Callable, current_owner: Callable,
               words: Callable, business: Callable) -> None:
    # typing.Annotated with local dependencies needs real objects, so handlers read them from defaults
    session_dep, owner_dep = Depends(get_session), Depends(current_owner)

    def page(request: Request, session: Session, name: str, status: int = 200, **context: Any) -> HTMLResponse:
        return templates.TemplateResponse(
            request, f"academy/{name}.html",
            {"biz": None, "p": programme(), "rupees": rupees, "score_names": SCORE_NAMES, **context, **words(request)},
            status_code=status)

    def back(path: str) -> RedirectResponse:
        return RedirectResponse(path, status_code=303)

    def known(n: int) -> dict | None:
        return next((m for m in programme()["modules"] if m["n"] == n), None)

    @app.get("/academy", response_class=HTMLResponse)
    def academy_home(request: Request, session: Session = session_dep, owner: Owner = owner_dep) -> HTMLResponse:
        status = {m["n"]: progress(session, owner.id, m["n"]) for m in programme()["modules"] if module(m["n"])}
        return page(request, session, "home", status=200, open=status)

    @app.get("/academy/programme", response_class=HTMLResponse)
    def academy_programme(request: Request, session: Session = session_dep, owner: Owner = owner_dep) -> HTMLResponse:
        return page(request, session, "programme", ready=[m["n"] for m in programme()["modules"] if module(m["n"])])

    @app.get("/academy/{n:int}", response_class=HTMLResponse, response_model=None)
    def academy_module(request: Request, n: int, session: Session = session_dep, owner: Owner = owner_dep) -> Any:
        plan = known(n)
        if plan is None:
            return back("/academy")
        m = module(n)
        return page(request, session, "module" if m else "planned", m=m, plan=plan, sc=simlab.scenario(n),
                    outcomes={o[0]: o for o in programme()["outcomes"]},
                    done=progress(session, owner.id, n) if m else None)

    @app.get("/academy/{n:int}/lesson/{k:int}", response_class=HTMLResponse, response_model=None)
    def academy_lesson(request: Request, n: int, k: int, session: Session = session_dep, owner: Owner = owner_dep) -> Any:
        m = module(n)
        if m is None or not 1 <= k <= len(m["lessons"]):
            return back(f"/academy/{n}")
        lesson = m["lessons"][k - 1]
        checks = []
        for i, q in enumerate(lesson["check"]):
            shown = list(q["o"])
            random.Random(f"{n}:{k}:{i}").shuffle(shown)
            checks.append({**q, "o": shown, "right": q["o"][0]})
        return page(request, session, "lesson", m=m, plan=known(n), lesson=lesson, checks=checks,
                    read=k in (load(session, owner.id, n, "lessons") or []))

    @app.post("/academy/{n:int}/lesson/{k:int}")
    def academy_lesson_done(n: int, k: int, session: Session = session_dep, owner: Owner = owner_dep) -> RedirectResponse:
        m = module(n)
        if m is None or not 1 <= k <= len(m["lessons"]):
            return back(f"/academy/{n}")
        store(session, owner.id, n, "lessons", sorted({*(load(session, owner.id, n, "lessons") or []), k}))
        return back(f"/academy/{n}/lesson/{k + 1}" if k < len(m["lessons"]) else f"/academy/{n}")

    @app.get("/academy/{n:int}/{part}", response_class=HTMLResponse, response_model=None)
    def academy_part(request: Request, n: int, part: str, session: Session = session_dep, owner: Owner = owner_dep) -> Any:
        m = module(n)
        if m is None or part not in ("cases", "practice", "resources", "test", "written", "portfolio", "simulation"):
            return back(f"/academy/{n}")
        context: dict[str, Any] = {"m": m, "plan": known(n)}
        if part == "test":
            seed = secrets.token_hex(4)
            context.update(questions=questions(n, seed), seed=seed, result=None, best=load(session, owner.id, n, "test"),
                           need=PASS_PERCENT)
        elif part == "written":
            context.update(saved=load(session, owner.id, n, "written"), kinds=WRITTEN, limit=MAX_TEXT)
        elif part == "portfolio":
            saved = load(session, owner.id, n, "portfolio") or {}
            context.update(saved=saved, limit=MAX_TEXT, loss=affordable_loss(saved))
        elif part == "simulation":
            context.update(sc=simlab.scenario(n), past=runs(session, owner.id, n))
        return page(request, session, part, **context)

    @app.post("/academy/{n:int}/test", response_class=HTMLResponse, response_model=None)
    async def academy_test(request: Request, n: int, session: Session = session_dep, owner: Owner = owner_dep) -> Any:
        if module(n) is None:
            return back(f"/academy/{n}")
        form = {k: str(v) for k, v in (await request.form()).items()}
        asked = questions(n, form.get("seed", "")[:16])
        for i, q in enumerate(asked):
            q["given"] = form.get(f"q{i}", "")
            q["ok"] = q["given"] == str(q["answer"])
        percent = round(100 * sum(q["ok"] for q in asked) / len(asked))
        best = load(session, owner.id, n, "test")
        if best is None or percent > best["percent"]:
            store(session, owner.id, n, "test", {"percent": percent})
        return page(request, session, "test", m=module(n), plan=known(n), questions=asked, seed="", result=percent,
                    best=None, need=PASS_PERCENT)

    @app.post("/academy/{n:int}/written", response_model=None)
    async def academy_written(request: Request, n: int, session: Session = session_dep, owner: Owner = owner_dep) -> Any:
        m = module(n)
        if m is None:
            return back(f"/academy/{n}")
        form = await request.form()
        names = [f"{kind}{i}" for kind in WRITTEN for i in range(len(m["assessment"][kind]))]
        answers = {k: str(form.get(k, "")).strip()[:MAX_TEXT] for k in names}
        if any(answers.values()):
            store(session, owner.id, n, "written", answers)
        return back(f"/academy/{n}/written")

    @app.post("/academy/{n:int}/portfolio", response_model=None)
    async def academy_portfolio(request: Request, n: int, session: Session = session_dep, owner: Owner = owner_dep) -> Any:
        m = module(n)
        if m is None:
            return back(f"/academy/{n}")
        form = await request.form()
        answers = {key: str(form.get(key, "")).strip()[:MAX_TEXT] for key, _ in m["deliverable"]["fields"]}
        if any(answers.values()):
            store(session, owner.id, n, "portfolio", answers)
        return back(f"/academy/{n}/portfolio")

    # ---- playing a simulation ----------------------------------------------------------------

    @app.post("/academy/{n:int}/simulation")
    def academy_start(n: int, difficulty: Annotated[str, Form()] = "", session: Session = session_dep,
                      owner: Owner = owner_dep) -> RedirectResponse:
        sc = simlab.scenario(n)
        if module(n) is None or difficulty not in simlab.DIFFICULTIES:
            return back(f"/academy/{n}/simulation" if module(n) else f"/academy/{n}")
        run = simlab.start(sc, difficulty, secrets.randbelow(10**6))
        row = AcademyRun(owner_id=owner.id, module=n, difficulty=difficulty, run_json=json.dumps(run, ensure_ascii=False))
        session.add(row)
        session.commit()
        session.refresh(row)
        return back(f"/academy/run/{row.id}")

    def own_run(session: Session, owner: Owner, run_id: int) -> AcademyRun | None:
        row = session.get(AcademyRun, run_id)
        return row if row and row.owner_id == owner.id and module(row.module) else None

    @app.get("/academy/run/{run_id:int}", response_class=HTMLResponse, response_model=None)
    def academy_run(request: Request, run_id: int, session: Session = session_dep, owner: Owner = owner_dep) -> Any:
        row = own_run(session, owner, run_id)
        if row is None:
            return back("/academy")
        sc, run, m = simlab.scenario(row.module), json.loads(row.run_json), module(row.module)
        now = simlab.stage(sc, run)
        context = {"m": m, "plan": known(row.module), "sc": sc, "run": run, "row": row, "state": run["state"]}
        if now is None:
            earlier = [r for r in runs(session, owner.id, row.module) if r["id"] != row.id]
            return page(request, session, "result", scores=simlab.scores(sc, run), ending=simlab.outcome(sc, run),
                        revise=[m["lessons"][k - 1] for k in simlab.revise(run)], earlier=earlier[:3], **context)
        total = sum(run["difficulty"] in s.get("levels", simlab.DIFFICULTIES) for s in sc["stages"])
        return page(request, session, "play", now=now, last=run["history"][-1] if run["history"] else None, total=total,
                    number=min(sum(h["stage"] != "recovery" for h in run["history"]) + 1, total),
                    options=[(o, simlab.available(run, o)) for o in now["options"]], **context)

    @app.post("/academy/run/{run_id:int}")
    def academy_decide(run_id: int, stage: Annotated[str, Form()] = "", option: Annotated[str, Form()] = "",
                       reason: Annotated[str, Form()] = "", session: Session = session_dep,
                       owner: Owner = owner_dep) -> RedirectResponse:
        row = own_run(session, owner, run_id)
        if row is None:
            return back("/academy")
        try:
            run = simlab.decide(simlab.scenario(row.module), json.loads(row.run_json), stage, option, reason)
        except ValueError:  # an old page, or an option that is not open: show the current stage again
            return back(f"/academy/run/{run_id}")
        row.run_json = json.dumps(run, ensure_ascii=False)
        if run["stage"] is None:
            row.finished_at = datetime.now(timezone.utc)
        session.add(row)
        session.commit()
        return back(f"/academy/run/{run_id}")
