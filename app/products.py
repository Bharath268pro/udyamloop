"""Products: the owner adds, edits, retires and restores the items they sell.

A price or cost change applies to days entered from then on: each saved day keeps the
cost and price it was entered with. Retired items stay in history but cannot be entered.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Mapping

from sqlmodel import Session, select

from app.records import Item, paise_to_rupees, rupees_to_paise

NAME = re.compile(r"^[a-z][a-z0-9-]{0,29}$")
MAX_RUPEES = Decimal("100000")


@dataclass(frozen=True)
class ProductForm:
    """The form as typed, kept so it can be shown again with its errors."""

    name: str = ""
    label_en: str = ""
    label_hi: str = ""
    price: str = ""
    cost: str = ""
    cost_estimated: bool = False
    keeps: bool = False  # keeps overnight (not thrown away at closing)
    made_as_needed: bool = False

    @classmethod
    def from_item(cls, it: Item) -> "ProductForm":
        return cls(
            name=it.name,
            label_en=it.label_en,
            label_hi=it.label_hi,
            price=_plain(paise_to_rupees(it.price_paise)),
            cost=_plain(paise_to_rupees(it.unit_cost_paise)),
            cost_estimated=it.cost_estimated,
            keeps=not it.perishable,
            made_as_needed=not it.made_once_a_day,
        )

    @classmethod
    def from_fields(cls, f: Mapping[str, str]) -> "ProductForm":
        return cls(
            name=f.get("name", "").strip().lower(),
            label_en=f.get("label_en", "").strip()[:60],
            label_hi=f.get("label_hi", "").strip()[:60],
            price=f.get("price", "").strip(),
            cost=f.get("cost", "").strip(),
            cost_estimated=f.get("cost_estimated") == "on",
            keeps=f.get("keeps") == "on",
            made_as_needed=f.get("made_as_needed") == "on",
        )


def _plain(amount: Decimal) -> str:
    return f"{amount:f}".rstrip("0").rstrip(".") if "." in f"{amount:f}" else f"{amount:f}"


def _money(raw: str, label: str, errors: list[str]) -> int | None:
    try:
        value = Decimal(raw.replace("₹", "").replace(",", ""))
    except InvalidOperation:
        errors.append(f"{label}: type a number of rupees, such as 8 or 4.50.")
        return None
    if not value.is_finite() or value < 0 or value > MAX_RUPEES:
        errors.append(f"{label}: must be between ₹0 and ₹1,00,000.")
        return None
    try:
        return rupees_to_paise(value)
    except ValueError:
        errors.append(f"{label}: use at most two digits after the point.")
        return None


def validate(session: Session, business_id: int, form: ProductForm, *, item_id: int | None = None) -> list[str]:
    """Plain-language problems with the form; empty when it can be saved."""
    errors: list[str] = []
    if not NAME.match(form.name):
        errors.append("Short name: one word in small letters, such as samosa or green-tea, used when typing a day.")
    else:
        clash = session.exec(
            select(Item).where(Item.business_id == business_id).where(Item.name == form.name)
        ).first()
        if clash is not None and clash.id != item_id:
            errors.append(f"There is already an item called {form.name}.")
    _money(form.price, "Price", errors)
    _money(form.cost, "Cost", errors)
    if form.keeps and form.made_as_needed:
        errors.append("An item that keeps overnight is not made as needed. Untick one of them.")
    return errors


def save(session: Session, business_id: int, form: ProductForm, *, item_id: int | None = None) -> Item:
    """Create or update an item. Call ``validate`` first; raises ``ValueError`` if the form is invalid."""
    problems = validate(session, business_id, form, item_id=item_id)
    if problems:
        raise ValueError("; ".join(problems))
    errors: list[str] = []
    price = _money(form.price, "Price", errors)
    cost = _money(form.cost, "Cost", errors)
    assert price is not None and cost is not None  # validated above
    if item_id is None:
        it = Item(business_id=business_id, name=form.name, unit_cost_paise=cost, price_paise=price)
    else:
        it = session.get(Item, item_id)
        if it is None or it.business_id != business_id:
            raise LookupError(f"no item {item_id}")
    it.name = form.name
    it.label_en = form.label_en
    it.label_hi = form.label_hi
    it.price_paise = price
    it.unit_cost_paise = cost
    it.cost_estimated = form.cost_estimated
    it.perishable = not form.keeps
    it.made_once_a_day = not form.made_as_needed
    session.add(it)
    session.commit()
    session.refresh(it)
    return it


def set_active(session: Session, business_id: int, item_id: int, active: bool) -> Item:
    it = session.get(Item, item_id)
    if it is None or it.business_id != business_id:
        raise LookupError(f"no item {item_id}")
    it.active = active
    session.add(it)
    session.commit()
    return it


def all_items(session: Session, business_id: int) -> list[Item]:
    return list(session.exec(select(Item).where(Item.business_id == business_id).order_by(Item.name)).all())
