from datetime import date, time
from decimal import Decimal

import pytest
from sqlmodel import Session, select

from app.capture import check_proposal, confirm_day, readback, run_entry
from app.forecast import DayRecord
from app.models import Extraction, ProposedLine, StandInModel
from app.recommend import purchase_findings
from app.records import DayEntry, LineInput, day_records, entries, make_engine, save_day, seed_sample
from app.sample import load_diary

MODEL = StandInModel()
TODAY = date(2026, 12, 14)


@pytest.fixture()
def session():
    engine = make_engine("sqlite://")
    with Session(engine) as s:
        yield s


@pytest.fixture()
def biz(session):
    """An empty stall with the four sample items, no history."""
    diary = load_diary()
    from app.records import Business, Item, rupees_to_paise

    b = Business(name="Test stall (invented)")
    session.add(b)
    session.flush()
    for it in diary.items:
        session.add(
            Item(
                business_id=b.id,
                name=it.name,
                label_en=it.label_en,
                unit_cost_paise=rupees_to_paise(it.unit_cost),
                price_paise=rupees_to_paise(it.price),
                perishable=it.perishable,
                cost_estimated=it.cost_estimated,
                made_once_a_day=it.made_once_a_day,
            )
        )
    session.commit()
    return b.id


# ---- stand-in parser -------------------------------------------------------

def test_parses_one_line():
    ext = MODEL.extract("bun bought 20 sold 14 left 6", ["bun", "tea"])
    assert ext.questions == ()
    (line,) = ext.lines
    assert (line.item, line.bought, line.sold, line.left) == ("bun", 20, 14, 6)
    assert line.opening is None  # not said; the checker decides the default


def test_parses_several_lines_and_sold_out_time():
    text = "bun bought 20 sold 20 left 0 soldout 18:30\ntea bought 50 sold 44 left 4"
    ext = MODEL.extract(text, ["bun", "tea"])
    assert ext.questions == ()
    assert ext.lines[0].sold_out_time == time(18, 30)
    assert ext.lines[1].sold == 44


def test_unknown_item_becomes_a_question_not_a_line():
    ext = MODEL.extract("samosa bought 10 sold 9 left 1", ["bun", "tea"])
    assert ext.lines == ()
    assert "samosa" in ext.questions[0]


def test_missing_count_is_asked_for():
    ext = MODEL.extract("bun bought 20 sold 14", ["bun"])
    (line,) = ext.lines
    assert line.left is None
    assert any("left" in q for q in ext.questions)


def test_non_number_is_asked_for_not_guessed():
    ext = MODEL.extract("bun bought twenty sold 14 left 6", ["bun"])
    assert ext.lines[0].bought is None
    assert any("twenty" in q for q in ext.questions)


def test_bad_sold_out_time_is_asked_for():
    ext = MODEL.extract("bun bought 20 sold 20 left 0 soldout 6pm", ["bun"])
    assert ext.lines[0].sold_out_time is None
    assert any("18:30" in q for q in ext.questions)


def test_unrecognised_words_are_reported():
    ext = MODEL.extract("bun bought 20 sold 14 left 6 extra", ["bun"])
    assert any("extra" in q for q in ext.questions)


# ---- checks, read-back, confirm ---------------------------------------------

def test_good_entry_is_ready_and_reads_back(session, biz):
    checked, text = run_entry(session, MODEL, biz, TODAY, "bun bought 20 sold 14 left 6\ntea bought 50 sold 44 left 4")
    assert checked.ready and not checked.questions
    assert "Bun: bought 20, sold 14, left 6" in text
    assert "Tea: bought 50, sold 44, left 4" in text
    assert text.endswith("Is this right? Reply yes, or tell me what to change.")


def test_readback_includes_opening_and_sold_out(session, biz):
    _, text = run_entry(session, MODEL, biz, TODAY, "puff bought 5 sold 5 left 0 soldout 11:30")
    assert "sold out at 11:30" in text


def test_nothing_is_saved_before_confirmation(session, biz):
    run_entry(session, MODEL, biz, TODAY, "bun bought 20 sold 14 left 6")
    session.commit()
    assert entries(session, biz) == []


def test_questions_block_readback(session, biz):
    checked, text = run_entry(session, MODEL, biz, TODAY, "bun bought 20 sold 14\ntea bought 50 sold 44 left 4")
    assert not checked.ready and text is None
    assert any("left" in q for q in checked.questions)


def test_missing_count_is_asked_once(session, biz):
    checked, _ = run_entry(session, MODEL, biz, TODAY, "bun bought 20 sold 14")
    assert [q for q in checked.questions if q.startswith("bun")] == ["bun: how many left? (for example: bun left 10)"]


def test_missing_count_from_a_model_that_asks_nothing_is_still_caught(session, biz):
    class Quiet:
        name = "quiet"

        def extract(self, text, item_names):
            return Extraction((ProposedLine("bun", bought=20, sold=14),))

    checked, _ = run_entry(session, Quiet(), biz, TODAY, "anything")
    assert checked.questions == ("bun: left is missing.",)


def test_impossible_counts_become_a_question(session, biz):
    checked, text = run_entry(session, MODEL, biz, TODAY, "bun bought 20 sold 15 left 6")
    assert not checked.ready and text is None
    assert "more than the 20 available" in checked.questions[0]


def test_duplicate_item_is_a_question(session, biz):
    checked, _ = run_entry(session, MODEL, biz, TODAY, "bun bought 20 sold 14 left 6\nbun bought 5 sold 5 left 0")
    assert not checked.ready
    assert any("written twice" in q for q in checked.questions)


def test_empty_text_is_a_question(session, biz):
    checked, text = run_entry(session, MODEL, biz, TODAY, "   ")
    assert not checked.ready and text is None
    assert checked.questions


def test_confirm_saves_the_day(session, biz):
    checked, _ = run_entry(session, MODEL, biz, TODAY, "bun bought 20 sold 14 left 6")
    entry = confirm_day(session, checked.day)
    assert entry.day == TODAY and entry.source == "typed"
    (rec,) = [r for r in day_records(session, biz) if r.day == TODAY]
    assert rec.line("bun").sold == 14


def test_confirm_refuses_stale_day_already_saved(session, biz):
    checked, _ = run_entry(session, MODEL, biz, TODAY, "bun bought 20 sold 14 left 6")
    confirm_day(session, checked.day)
    with pytest.raises(Exception):
        confirm_day(session, checked.day)  # one entry per day; the database refuses


def test_proposal_never_bypasses_checks_directly(session, biz):
    """Even a model that proposes an impossible line cannot get it saved through this path."""

    class Bad:
        name = "bad"

        def extract(self, text, item_names):
            return Extraction((ProposedLine("bun", bought=5, sold=9, left=0),))

    checked, text = run_entry(session, Bad(), biz, TODAY, "anything")
    assert not checked.ready and text is None


def test_readback_names_the_day_type(session, biz):
    checked, _ = run_entry(session, MODEL, biz, TODAY, "bun bought 20 sold 14 left 6")
    assert readback(checked.day).splitlines()[0] == "Day 2026-12-14 (normal day):"
    checked, _ = run_entry(session, MODEL, biz, TODAY, "bun bought 20 sold 14 left 6", day_type="market")
    assert readback(checked.day).splitlines()[0] == "Day 2026-12-14 (market day):"


def test_market_day_is_saved_as_market_day(session, biz):
    checked, _ = run_entry(session, MODEL, biz, TODAY, "bun bought 20 sold 14 left 6", day_type="market")
    entry = confirm_day(session, checked.day)
    assert entry.day_type == "market"


def test_unknown_day_type_is_a_question(session, biz):
    checked, text = run_entry(session, MODEL, biz, TODAY, "bun bought 20 sold 14 left 6", day_type="festival")
    assert not checked.ready and text is None
    assert "not a day type" in checked.questions[0]


def test_spoiling_item_opens_at_zero_without_asking(session, biz):
    checked, _ = run_entry(session, MODEL, biz, TODAY, "bun bought 20 sold 14 left 6")
    assert checked.ready
    assert checked.day.lines[0].opening == 0


def test_keeping_item_carries_yesterday_over(session, biz):
    """Biscuits keep: today's opening stock is yesterday's closing stock, not zero."""
    first, _ = run_entry(session, MODEL, biz, date(2026, 12, 13), "biscuit opening 0 bought 10 sold 3 left 7")
    confirm_day(session, first.day)
    checked, _ = run_entry(session, MODEL, biz, TODAY, "biscuit bought 0 sold 4 left 3")
    assert checked.ready, checked.questions
    assert checked.day.lines[0].opening == 7


def test_keeping_item_with_no_earlier_day_asks_for_opening(session, biz):
    checked, text = run_entry(session, MODEL, biz, TODAY, "biscuit bought 0 sold 4 left 3")
    assert not checked.ready and text is None
    assert "start of the day" in checked.questions[0]


def test_stated_opening_is_used_when_given(session, biz):
    checked, _ = run_entry(session, MODEL, biz, TODAY, "biscuit opening 5 bought 0 sold 4 left 1")
    assert checked.ready and checked.day.lines[0].opening == 5


# ---- integration: typed days through the stand-in into the same findings ----

def test_typed_history_reproduces_sample_findings(session, biz):
    """Type the invented diary in, confirm each day, and check the buying findings match the file.

    Stand-in model only. This tests the pipeline's wiring, not the model's ability to read speech or Hindi.
    """
    diary = load_diary()
    for d in diary.days:
        lines = []
        for ln in d.lines:
            words = f"{ln.item} bought {ln.bought} sold {ln.sold} left {ln.left}"
            if not diary.item(ln.item).perishable:  # items that keep: the owner always says the opening count
                words += f" opening {ln.opening}"
            if ln.sold_out_time:
                words += f" soldout {ln.sold_out_time.strftime('%H:%M')}"
            lines.append(words)
        checked, _ = run_entry(session, MODEL, biz, d.day, "\n".join(lines), day_type=d.day_type)
        assert checked.ready, checked.questions
        confirm_day(session, checked.day, source="typed")

    typed = purchase_findings(day_records(session, biz))
    from_file = purchase_findings(diary.day_records())
    assert [(f.item, f.kind, f.suggested_qty) for f in typed] == [(f.item, f.kind, f.suggested_qty) for f in from_file]
    assert all(e.source == "typed" for e in entries(session, biz))
