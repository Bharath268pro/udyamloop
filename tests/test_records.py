from datetime import date, time
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.calc import EntryError, day_summary
from app.records import (
    DayEntry,
    Item,
    ItemLine,
    LineInput,
    entries,
    item_days_for_entry,
    make_engine,
    paise_to_rupees,
    rupees_to_paise,
    save_day,
    seed_sample,
)
from app.sample import load_diary


@pytest.fixture()
def session():
    engine = make_engine("sqlite://")
    with Session(engine) as s:
        yield s


@pytest.fixture()
def seeded(session):
    biz_id = seed_sample(session, load_diary())
    session.commit()
    return session, biz_id


def test_paise_conversion_is_exact():
    assert rupees_to_paise(Decimal("4.50")) == 450
    assert paise_to_rupees(450) == Decimal("4.5")
    with pytest.raises(ValueError):
        rupees_to_paise(Decimal("4.505"))


def test_seeded_history_matches_diary_calculations(seeded):
    session, biz_id = seeded
    diary = load_diary()
    saved = entries(session, biz_id)
    assert [e.day for e in saved] == [d.day for d in diary.days]
    for entry, day in zip(saved, diary.days):
        from_db = day_summary(item_days_for_entry(session, entry.id))
        from_file = day_summary(diary.item_days(day))
        assert from_db.revenue == from_file.revenue
        assert from_db.contribution == from_file.contribution
        assert from_db.wasted_cost == from_file.wasted_cost
        assert entry.source == "sample"


def test_price_change_does_not_rewrite_history(seeded):
    session, biz_id = seeded
    bun = session.exec(select(Item).where(Item.business_id == biz_id, Item.name == "bun")).one()
    first = entries(session, biz_id)[0]
    before = day_summary(item_days_for_entry(session, first.id)).revenue
    bun.price_paise = 1000
    session.add(bun)
    session.commit()
    assert day_summary(item_days_for_entry(session, first.id)).revenue == before


def test_new_day_uses_current_price(seeded):
    session, biz_id = seeded
    bun = session.exec(select(Item).where(Item.business_id == biz_id, Item.name == "bun")).one()
    bun.price_paise = 900
    session.add(bun)
    entry = save_day(session, biz_id, date(2026, 12, 14), [LineInput("bun", 14, 13, 1)])
    session.commit()
    (d,) = item_days_for_entry(session, entry.id)
    assert d.price == Decimal("9")


def test_impossible_day_is_not_saved(seeded):
    session, biz_id = seeded
    with pytest.raises(EntryError):
        save_day(session, biz_id, date(2026, 12, 14), [LineInput("bun", 10, 11, 0)])
    session.rollback()
    assert all(e.day != date(2026, 12, 14) for e in entries(session, biz_id))


def test_unknown_item_is_refused(seeded):
    session, biz_id = seeded
    with pytest.raises(KeyError):
        save_day(session, biz_id, date(2026, 12, 14), [LineInput("vada", 10, 5, 5)])


def test_one_entry_per_day(seeded):
    session, biz_id = seeded
    with pytest.raises(IntegrityError):
        save_day(session, biz_id, date(2026, 11, 30), [LineInput("bun", 20, 14, 6)])
        session.commit()


def test_database_refuses_overselling_even_without_app_checks(seeded):
    session, biz_id = seeded
    entry = entries(session, biz_id)[0]
    bun = session.exec(select(Item).where(Item.business_id == biz_id, Item.name == "bun")).one()
    line = session.exec(select(ItemLine).where(ItemLine.entry_id == entry.id, ItemLine.item_id == bun.id)).one()
    line.sold = 25
    session.add(line)
    with pytest.raises(IntegrityError):
        session.commit()


def test_foreign_keys_are_enforced(session):
    session.add(DayEntry(business_id=999, day=date(2026, 12, 1)))
    with pytest.raises(IntegrityError):
        session.commit()


def test_unknown_day_type_is_refused(seeded):
    session, biz_id = seeded
    session.add(DayEntry(business_id=biz_id, day=date(2026, 12, 20), day_type="festival-ish"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_database_history_gives_same_findings_as_diary(seeded):
    from app.recommend import purchase_findings
    from app.records import day_records

    session, biz_id = seeded
    from_db = purchase_findings(day_records(session, biz_id))
    from_file = purchase_findings(load_diary().day_records())
    assert from_db == from_file


def test_made_once_a_day_round_trips(seeded):
    session, biz_id = seeded
    tea = session.exec(select(Item).where(Item.business_id == biz_id, Item.name == "tea")).one()
    assert tea.made_once_a_day is False
    first = entries(session, biz_id)[0]
    by_item = {d.item: d for d in item_days_for_entry(session, first.id)}
    assert by_item["tea"].made_once_a_day is False and by_item["bun"].made_once_a_day is True


def test_sold_out_time_round_trips(seeded):
    session, biz_id = seeded
    entry = entries(session, biz_id)[0]
    puff = session.exec(select(Item).where(Item.business_id == biz_id, Item.name == "puff")).one()
    line = session.exec(select(ItemLine).where(ItemLine.entry_id == entry.id, ItemLine.item_id == puff.id)).one()
    assert line.sold_out_time == time(11, 30)
