"""The Academy's simulation engine: a business that changes only by written rules.

A scenario file gives the starting numbers, the stages, the options and what each option
does. This module runs it. Given the same scenario, difficulty, seed and decisions, the
result is always the same, so a learner can replay and compare. The seed only chooses
which scheduled event happens. No language model takes part in any number or score.

One trading week:
    demand served = min(customers wanting to buy, hours / hours for one, cash / cost of one)
    customers     = weekly demand x (0.4 + satisfaction / 100)
    revenue       = units sold x price
    gross profit  = revenue - units sold x cost of one
    net profit    = gross profit - weekly fixed cost
    cash          = previous cash + net profit - household draw - loan repayment
"""

from __future__ import annotations

import json
import math
import random
from copy import deepcopy
from functools import lru_cache
from typing import Any, Mapping

from app.learning import COURSE_DIR

ACADEMY_DIR = COURSE_DIR.parent / "academy"
DIFFICULTIES = ("beginner", "intermediate", "advanced")
COMPARE = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, "<": lambda a, b: a < b,
           "==": lambda a, b: a == b}
BOUNDS = {"satisfaction": (0, 100), "evidence": (0, 10), "skill_make": (1, 5), "skill_sell": (1, 5), "hours": (0, 80)}
SCORES = ("decision", "financial", "operations", "customers", "risk", "strategy")
WEIGHTS = {"decision": 25, "financial": 20, "operations": 15, "customers": 15, "risk": 15, "strategy": 10}


@lru_cache(maxsize=None)
def scenario(number: int) -> dict | None:
    path = ACADEMY_DIR / f"sim{number:02d}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _clamp(name: str, value: float) -> float:
    low, high = BOUNDS.get(name, (-math.inf, math.inf))
    return min(max(value, low), high)


def holds(state: Mapping[str, float], rule: list) -> bool:
    """One written condition, such as ["cash", ">=", 2000]. The right side may name another number."""
    name, op, right = rule
    return COMPARE[op](state[name], state[right] if isinstance(right, str) else right)


def apply(state: dict[str, float], effects: Mapping[str, Mapping[str, float]]) -> None:
    for name, value in effects.get("set", {}).items():
        state[name] = value
    for name, value in effects.get("add", {}).items():
        state[name] = state.get(name, 0) + value
    for name, value in effects.get("times", {}).items():
        state[name] = round(state[name] * value, 2)
    for name in list(state):
        state[name] = _clamp(name, state[name])


def trade_week(state: dict[str, float]) -> dict[str, float]:
    """Move the business forward by one week and return that week's figures."""
    wanting = units = 0
    if state["demand"] and state["price"]:
        wanting = math.floor(state["demand"] * (0.4 + state["satisfaction"] / 100) + 0.5)
        can_make = math.floor(state["hours"] / state["hours_unit"] + 1e-9)
        can_buy = math.floor(max(state["cash"], 0) / state["unit_cost"] + 1e-9)
        units = min(wanting, can_make, can_buy)
    revenue, cost = units * state["price"], units * state["unit_cost"]
    fixed = state["fixed"] if state["demand"] else 0
    profit = revenue - cost - fixed
    state["cash"] = round(state["cash"] + profit - state["home"] - state["repay"], 2)
    state["wanted"] += wanting
    state["sold"] += units
    state["revenue"] = round(state["revenue"] + revenue, 2)
    state["profit"] = round(state["profit"] + profit, 2)
    if wanting:
        change = (state["skill_make"] - 3) * 2 - (3 if units < wanting else 0)
        state["satisfaction"] = _clamp("satisfaction", state["satisfaction"] + change)
    state["week"] += 1
    state["lowest_cash"] = min(state["lowest_cash"], state["cash"])
    return {"week": state["week"], "wanted": wanting, "sold": units, "revenue": revenue, "costs": round(cost + fixed, 2),
            "profit": round(profit, 2), "cash": state["cash"]}


# ---- a run --------------------------------------------------------------------------------

def start(sc: Mapping[str, Any], difficulty: str, seed: int) -> dict:
    """A new run. Everything needed to continue it is inside the returned value."""
    if difficulty not in DIFFICULTIES:
        raise ValueError(difficulty)
    state = {"cash": 0, "week": 0, "wanted": 0, "sold": 0, "revenue": 0, "profit": 0, "demand": 0, "price": 0, "unit_cost": 1,
             "hours_unit": 1, "fixed": 0, "repay": 0, "loan": 0, "home": 0, **sc["start"], **sc["difficulty"][difficulty]["start"]}
    state["lowest_cash"] = state["cash"]
    run = {"difficulty": difficulty, "seed": seed, "state": state, "history": [], "recovered": False, "stage": None}
    run["stage"] = _next(sc, run, None)
    _enter(sc, run)
    return run


def stage(sc: Mapping[str, Any], run: Mapping[str, Any]) -> dict | None:
    """The stage being played, with the event chosen for this run; None when finished."""
    if run["stage"] is None:
        return None
    if run["stage"] == "recovery":
        return {"id": "recovery", **sc["recovery"]}
    found = next(s for s in sc["stages"] if s["id"] == run["stage"])
    if "events" not in found:
        return found
    pool = [e for e in found["events"] if run["difficulty"] in e.get("levels", DIFFICULTIES)]
    chosen = random.Random(f"{run['seed']}:{found['id']}").choice(pool)
    return {**found, **chosen, "id": found["id"], "event": chosen["id"]}


def _next(sc: Mapping[str, Any], run: Mapping[str, Any], after: str | None) -> str | None:
    ids = [s["id"] for s in sc["stages"] if run["difficulty"] in s.get("levels", DIFFICULTIES)]
    return ids[0] if after is None else next(iter(ids[ids.index(after) + 1:]), None)


def _enter(sc: Mapping[str, Any], run: dict) -> None:
    """Apply what happens on arriving at a stage, such as a price rise, before the learner decides."""
    s = stage(sc, run)
    if s:
        apply(run["state"], s.get("on_enter", {}))


def available(run: Mapping[str, Any], option: Mapping[str, Any]) -> bool:
    return all(holds(run["state"], rule) for rule in option.get("needs", []))


def _quality(state: Mapping[str, float], option: Mapping[str, Any]) -> dict[str, int]:
    """How sound the choice was in this situation: the first matching case, else the usual score."""
    for case in option.get("judge_if", []):
        if all(holds(state, rule) for rule in case["when"]):
            return case
    return option["judge"]


def decide(sc: Mapping[str, Any], run: dict, stage_id: str, option_id: str, reason: str = "") -> dict:
    """Return the run after one decision. Raises ValueError for a stale, unknown or impossible choice."""
    run = deepcopy(run)
    s = stage(sc, run)
    if s is None or s["id"] != stage_id:
        raise ValueError("this decision has already been made")
    option = next((o for o in s["options"] if o["id"] == option_id), None)
    if option is None or not available(run, option):
        raise ValueError("that option is not available")
    state = run["state"]
    before = dict(state)
    judged = _quality(state, option)
    apply(state, option.get("effects", {}))
    state["lowest_cash"] = min(state["lowest_cash"], state["cash"])
    weeks = [trade_week(state) for _ in range(option.get("weeks", 0))]
    apply(state, option.get("after", {}))
    run["history"].append({
        "stage": s["id"], "event": s.get("event"), "title": s["title"], "option": option["id"], "label": option["label"],
        "reason": reason.strip()[:600], "decision": judged["decision"], "strategy": judged["strategy"],
        "result": judged.get("result", option["result"]), "expert": s["expert"], "lesson": s["lesson"], "weeks": weeks,
        "changes": {k: round(state[k] - before[k], 2) for k in sc["show"] if round(state[k] - before[k], 2)}})
    if s["id"] == "recovery":
        run["stage"] = run.pop("resume")
        _enter(sc, run)
        return run
    following = _next(sc, run, s["id"])
    if following and not run["recovered"] and all(holds(state, r) for r in sc["recovery"]["when"]):
        run.update(recovered=True, resume=following, stage="recovery")
        return run
    run["stage"] = following
    _enter(sc, run)
    return run


# ---- results --------------------------------------------------------------------------------

def scores(sc: Mapping[str, Any], run: Mapping[str, Any]) -> dict[str, int]:
    """Six scores from 0 to 100 and a weighted overall score, all from recorded numbers."""
    state, made = run["state"], run["history"]
    average = lambda key: round(sum(h[key] for h in made) / len(made) * 10) if made else 0  # noqa: E731
    risk = 100
    risk -= 35 if state["savings"] < state["reserve"] else 0
    risk -= 25 if state["loan"] > 0 else 0
    risk -= 20 if state["lowest_cash"] < sc["scoring"]["low_cash"] else 0
    risk -= 20 if state["evidence"] < sc["scoring"]["evidence"] else 0
    out = {
        "decision": average("decision"),
        "financial": round(min(max(50 + 50 * state["profit"] / sc["scoring"]["profit_target"], 0), 100)),
        "operations": round(100 * state["sold"] / state["wanted"]) if state["wanted"] else 50,
        "customers": round(state["satisfaction"]), "risk": max(risk, 0), "strategy": average("strategy"),
    }
    out["overall"] = round(sum(out[k] * w for k, w in WEIGHTS.items()) / 100)
    return out


def outcome(sc: Mapping[str, Any], run: Mapping[str, Any]) -> str:
    """"win", "partly" or "stop", from the scenario's written conditions."""
    if all(holds(run["state"], r) for r in sc["win"]["when"]):
        return "win"
    return "stop" if any(holds(run["state"], r) for r in sc["fail"]["when"]) else "partly"


def revise(run: Mapping[str, Any]) -> list[int]:
    """Lessons to read again: those behind the weaker decisions, weakest first."""
    weak = sorted((h for h in run["history"] if h["decision"] <= 5), key=lambda h: h["decision"])
    return list(dict.fromkeys(h["lesson"] for h in weak))
