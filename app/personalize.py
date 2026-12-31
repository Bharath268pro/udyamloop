"""The owner's business profile, and the course examples and module tests built from it.

Every owner gets the same modules and the same teaching text. Only the examples, tasks and
test questions change: their {slots} are filled from the owner's product, prices and dream.
Code calculates every number and every numeric answer; no language model is involved here.

Content lives in ``data/course``. Every text there is ``[English, Hindi]``. Where wording
depends on the business it is an object instead, keyed by the first match among: "loss"
(cost is not below price), the kind of business, "fresh" or "keeps", and the sector.
To add a sector, add it with its kinds to ``sectors.json`` and to the sector-keyed texts.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import asdict, dataclass
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation
from functools import lru_cache
from typing import Any, Mapping, Sequence

from sqlmodel import Session, select

from app.learning import COURSE_DIR, text_in
from app.records import BusinessProfile, paise_to_rupees, rupees_to_paise

MAX_PRODUCT, MAX_VISION = 40, 300
PAYBACK_WEEKS = 20  # in the example investment
MAX_MONEY, MAX_WEEKLY = Decimal("1000000"), 100000


@lru_cache(maxsize=1)
def sectors() -> dict:
    with (COURSE_DIR / "sectors.json").open(encoding="utf-8") as f:
        data = json.load(f)
    for key, kind in data["kinds"].items():
        if kind["sector"] not in data["sectors"] or kind["unit"] not in data["units"]:
            raise ValueError(f"business kind {key} names an unknown sector or unit")
        if not 0 < kind["cost"] < kind["price"]:
            raise ValueError(f"business kind {key} needs a typical price above its cost")
    return data


# ---- the form -----------------------------------------------------------------------

@dataclass(frozen=True)
class ProfileForm:
    """The business questions as typed. Money and weekly sales may be left empty."""

    kind: str = ""
    product: str = ""
    unit: str = ""
    price: str = ""
    cost: str = ""
    weekly: str = ""
    dream: str = ""
    vision: str = ""

    @classmethod
    def from_fields(cls, fields: Mapping[str, str]) -> ProfileForm:
        return cls(**{name: " ".join(str(fields.get(f"biz_{name}", "")).split()) for name in cls.__dataclass_fields__})

    @classmethod
    def from_row(cls, row: BusinessProfile | None) -> ProfileForm:
        if row is None:
            return cls()

        def money(paise: int | None) -> str:
            return "" if paise is None else f"{paise_to_rupees(paise):f}".removesuffix(".00")

        return cls(row.kind, row.product, row.unit, money(row.price_paise), money(row.cost_paise),
                   "" if row.weekly is None else str(row.weekly), row.dream, row.vision)


def _money(raw: str) -> Decimal | None:
    """Rupees with at most two decimals; None when empty. Raises ValueError when not an amount."""
    raw = raw.replace("₹", "").replace(",", "").strip()
    if not raw:
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ValueError(raw) from None
    if not value.is_finite() or not 1 <= value <= MAX_MONEY or value != value.quantize(Decimal("0.01")):
        raise ValueError(raw)
    return value


def _weekly(raw: str) -> int | None:
    if not raw:
        return None
    if not (raw.isascii() and raw.isdigit()) or not 1 <= int(raw) <= MAX_WEEKLY:
        raise ValueError(raw)
    return int(raw)


def check(form: ProfileForm) -> list[str]:
    """Names of the fields to correct; empty when the form can be saved."""
    s = sectors()
    bad = [name for name, known in (("kind", s["kinds"]), ("unit", s["units"]), ("dream", s["dreams"]))
           if getattr(form, name) not in known]
    if not 1 <= len(form.product) <= MAX_PRODUCT:
        bad.append("product")
    if len(form.vision) > MAX_VISION:
        bad.append("vision")
    for name, read in (("price", _money), ("cost", _money), ("weekly", _weekly)):
        try:
            read(getattr(form, name))
        except ValueError:
            bad.append(name)
    return bad


def save(session: Session, owner_id: int, form: ProfileForm) -> BusinessProfile:
    """Keep the answers as a new row; the latest row is used. Call ``check`` first."""
    price, cost = _money(form.price), _money(form.cost)
    row = BusinessProfile(
        owner_id=owner_id, kind=form.kind, product=form.product, unit=form.unit,
        price_paise=None if price is None else rupees_to_paise(price),
        cost_paise=None if cost is None else rupees_to_paise(cost),
        weekly=_weekly(form.weekly), dream=form.dream, vision=form.vision)
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def profile(session: Session, owner_id: int) -> BusinessProfile | None:
    return session.exec(select(BusinessProfile).where(BusinessProfile.owner_id == owner_id)
                        .order_by(BusinessProfile.id.desc())).first()


# ---- figures and slots ----------------------------------------------------------------

@dataclass(frozen=True)
class Figures:
    price: Decimal
    cost: Decimal
    weekly: int
    source: str  # "own" | "part" (some typical) | "typical" | "loss" (own cost is not below own price)


def figures(p: BusinessProfile) -> Figures:
    """The owner's numbers, with the kind's typical ones where hers are missing or leave no margin."""
    kind = sectors()["kinds"][p.kind]
    weekly = p.weekly or kind["weekly"]
    typical_price, typical_cost = Decimal(kind["price"]), Decimal(kind["cost"])
    price = None if p.price_paise is None else paise_to_rupees(p.price_paise)
    cost = None if p.cost_paise is None else paise_to_rupees(p.cost_paise)
    if price is not None and cost is not None:
        if cost >= price:
            return Figures(typical_price, typical_cost, weekly, "loss")
        return Figures(price, cost, weekly, "own" if p.weekly else "part")
    share = typical_cost / typical_price  # keep the kind's usual ratio around the one number we have
    if price is not None:
        return Figures(price, _round(price * share, price), weekly, "part")
    if cost is not None:
        return Figures(_round(cost / share, cost), cost, weekly, "part")
    return Figures(typical_price, typical_cost, weekly, "part" if p.weekly else "typical")


def _round(amount: Decimal, scale: Decimal) -> Decimal:
    """Whole rupees for ordinary amounts, paise for small ones."""
    return amount.quantize(Decimal(1) if scale >= 10 else Decimal("0.01"), rounding=ROUND_HALF_UP)


def rupees(amount: Decimal) -> str:
    """₹1,50,000 style, with paise only when needed."""
    amount = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    whole, paise = f"{abs(amount):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    while head:
        tail, head = f"{head[-2:]},{tail}", head[:-2]
    return f"{'-' if amount < 0 else ''}₹{tail}{'' if paise == '00' else '.' + paise}"


def slots(p: BusinessProfile, language: str) -> dict[str, str]:
    """Every {slot} the course text may use, worded in one language."""
    s, f = sectors(), figures(p)
    kind, unit = s["kinds"][p.kind], s["units"][p.unit]
    price, cost, n = f.price, f.cost, f.weekly
    margin = price - cost
    rise = min(max(_round(cost / 10, cost), Decimal("0.01")), _round(margin / 2, margin)) or Decimal("0.01")
    left = max(2, n // 4)
    shop = cost + _round(margin * Decimal("0.6"), margin)
    be_n, ad_n, big_n = max(10, n * 2), max(4, n // 4), max(10, n * 3)
    spent, income, earned = cost * n, price * n, margin * n
    month = earned * 4
    emi = _round(month / 4, month)
    pack, freight, online = _round(cost * Decimal("0.15"), cost), _round(price * Decimal("0.4"), price), _round(price / 5, price)
    landed = cost + pack + freight
    disc = max(_round(margin / 4, margin), Decimal("0.01"))
    disc_n = math.ceil(earned / (margin - disc)) if margin > disc else n * 2
    failed, slow = max(1, math.ceil(n / 10)), max(1, n * 7 // 10)
    gain = left * margin  # what selling the extra quantity would earn in a week
    loan, export_price = _round(emi * 12 / Decimal("1.1"), month), _round(landed * Decimal("1.25"), landed)
    money = {
        "price": price, "cost": cost, "margin": margin, "price_plus_cost": price + cost,
        "income": income, "spent": spent, "earned": earned, "spent2": spent * 2,
        "rise": rise, "cost2": cost + rise, "margin2": margin - rise, "margin_plus_rise": margin + rise,
        "left_loss": left * cost, "left_price": left * price, "left_margin": left * margin,
        "open_cash": spent * 2, "after_spend": spent, "end_cash": spent + income, "year_income": income * 52,
        "margin12": margin * 12, "price12": price * 12, "ad": margin * ad_n, "fixed": margin * be_n,
        "big_cost": big_n * cost, "big_income": big_n * price, "bulk_save": big_n * rise, "bulk_save2": big_n * rise * 2,
        "wh": shop, "wh_margin": shop - cost, "wh_earned": (shop - cost) * n,
        "online": online, "online_cost": cost + online,
        "month_earned": month, "emi": emi, "month_left": month - emi, "month_plus_emi": month + emi,
        "pack": pack, "freight": freight, "landed": landed, "cost_pack": cost + pack, "landed_price": landed + price,
        "disc": disc, "disc_price": price - disc, "disc_margin": margin - disc, "fail_cost": failed * cost,
        "earn_slow": margin * slow, "earn_up": margin * (n + left), "month_income": income * 4, "month_spent": spent * 4,
        "cac": margin / 2, "mix_earned": earned + (shop - cost) * n, "rise_n": rise * n,
        "mach": gain * PAYBACK_WEEKS, "mach_gain": gain, "loan": loan, "emi12": emi * 12, "interest": emi * 12 - loan,
        "exp_price": export_price, "exp_margin": export_price - landed, "margin_home": margin,
        "own_price": paise_to_rupees(p.price_paise or 0), "own_cost": paise_to_rupees(p.cost_paise or 0),
    }
    counts = {"n": n, "left": left, "n_up": n + left, "n_total": n * 2 + left, "wh_n": n, "big_n": big_n,
              "be_n": be_n, "be_half": be_n // 2, "be_double": be_n * 2,
              "reach": n * 10, "reach_half": n * 5, "disc_n": disc_n, "fail_n": failed, "n_slow": slow, "n2": n * 2,
              "rop": n * 2 + left, "target_n": be_n + n, "ad_new": ad_n * 2, "mach_weeks": PAYBACK_WEEKS,
              "mach_weeks2": PAYBACK_WEEKS * 2,
              "ad_n": ad_n, "ad_half": ad_n // 2, "ad_double": ad_n * 2}
    words = {k: text_in(kind[k], language)
             for k in ("materials", "variant", "buyers", "market", "story", "check", "partner")}
    return {
        **{k: rupees(v) for k, v in money.items()}, **{k: str(v) for k, v in counts.items()}, **words,
        "margin_pct": f"{100 * margin / price:.0f}%",
        "p": p.product, "e": text_in(kind["export"], language) if kind["export"] else p.product,
        "unit": unit[2] if language == "hi" else unit[0], "units": unit[2] if language == "hi" else unit[1],
        "dream": text_in(s["dreams"][p.dream], language),
    }


# ---- lessons and tests ------------------------------------------------------------------

def _variant(node: Any, p: BusinessProfile) -> Any:
    """The wording for this business when a text has several, else the text itself."""
    if not isinstance(node, dict):
        return node
    kind = sectors()["kinds"][p.kind]
    keys = (["loss"] if figures(p).source == "loss" else []) + [
        p.kind, "keeps" if kind["keeps"] else "fresh", kind["sector"]]
    return next(node[k] for k in keys if k in node)


def lesson(module: Mapping[str, Any], p: BusinessProfile, language: str) -> dict:
    """One module worded for one owner: shared teaching text, personal examples and task."""
    values = slots(p, language)

    def own(node: Any) -> str:
        return text_in(_variant(node, p), language).format_map(values)

    return {
        "id": module["id"], "title": text_in(module["title"], language), "goal": text_in(module["goal"], language),
        "facts": text_in(module["facts"], language) if "facts" in module else None,
        "sections": [{"heading": text_in(s["h"], language), "text": text_in(s["text"], language),
                      "example": own(s["ex"])} for s in module["sections"]],
        "outcomes": [text_in(o, language) for o in module["outcomes"]],
        "tool": {"title": text_in(module["tool"]["title"], language),
                 "rows": [(own(label), own(value)) for label, value in module["tool"]["rows"]]},
        "terms": [(text_in(term, language), text_in(meaning, language)) for term, meaning in module["terms"]],
        "task": own(module["do"]),
    }


@dataclass
class Question:
    topic: str  # the section to read again when this is answered wrong
    text: str
    options: list[str]
    answer: int
    why: str


def build_test(module: Mapping[str, Any], p: BusinessProfile, language: str, seed: int) -> list[Question]:
    """The module's questions for this business. In the content the right option comes first; here it is shuffled."""
    values, rng, out = slots(p, language), random.Random(seed), []

    def own(node: Any) -> str:
        return text_in(node, language).format_map(values)

    for q in module["questions"]:
        shown = list(dict.fromkeys(own(o) for o in _variant(q["o"], p)))  # equal amounts appear once
        right = shown[0]
        rng.shuffle(shown)
        out.append(Question(text_in(module["sections"][q["s"]]["h"], language), own(_variant(q["q"], p)),
                            shown, shown.index(right), own(_variant(q["why"], p))))
    return out


def to_json(questions: Sequence[Question]) -> list[dict]:
    return [asdict(q) for q in questions]


def need_right(total: int, share: Decimal) -> int:
    return int((share * total).to_integral_value(rounding=ROUND_CEILING))


def model_facts(p: BusinessProfile, language: str) -> dict:
    """What a language model may know when it rewords the examples: the business, never the person."""
    s, v = sectors(), slots(p, language)
    return {"product": p.product, "kind": text_in(s["kinds"][p.kind]["label"], language), "dream": v["dream"],
            "owner_words_about_her_vision": p.vision}
