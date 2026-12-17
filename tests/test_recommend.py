from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.calc import ItemDay
from app.forecast import DayRecord
from app.recommend import pick_one, purchase_finding, purchase_findings, replay, trial_step
from app.sample import load_diary

D = Decimal
PROPOSAL = [12, 14, 15, 13, 16, 14, 12, 15, 14, 13]


@pytest.fixture(scope="module")
def sample_history():
    return load_diary().day_records()


def make_history(sales, bought=20, cost="5", price="8", perishable=True, **kw):
    out = []
    for i, s in enumerate(sales):
        line = ItemDay("bun", D(cost), D(price), bought=bought, sold=s, left=bought - s, perishable=perishable, **kw)
        out.append(DayRecord(date(2026, 11, 2) + timedelta(days=i), "normal", (line,)))
    return out


def test_replay_matches_proposal_table():
    assert replay(PROPOSAL, 20, D("8"), D("5")) == D("10.4")
    assert replay(PROPOSAL, 14, D("8"), D("5")) == D("37.2")
    assert replay(PROPOSAL, 13, D("8"), D("5")) == D("37.4")
    assert replay(PROPOSAL, 12, D("8"), D("5")) == D("36")


def test_bun_buy_less(sample_history):
    f = purchase_finding(sample_history, "bun")
    assert f.kind == "buy_less"
    assert (f.current_qty, f.suggested_qty) == (20, 13)
    assert f.target_share == D("0.375")
    assert f.replay_now == D("10.4") and f.replay_suggested == D("37.4")
    assert f.daily_gain == D("27.0")
    assert f.avg_leftover == D("6.2") and f.avg_leftover_cost == D("31.0")
    assert f.days_used == 10 and f.ran_out_days == 0
    assert not f.estimated


def test_tea_made_as_needed_is_skipped(sample_history):
    f = purchase_finding(sample_history, "tea")
    assert (f.kind, f.reason) == ("not_applicable", "made_as_needed")
    assert not f.actionable


def test_same_tea_figures_if_made_once_a_day(sample_history):
    """If an owner says tea is brewed once, the rule applies again and flags the estimated cost."""
    once = [
        DayRecord(d.day, d.day_type, tuple(
            replace(ln, made_once_a_day=True) if ln.item == "tea" else ln for ln in d.lines
        ))
        for d in sample_history
    ]
    f = purchase_finding(once, "tea")
    assert f.kind == "buy_less"
    assert (f.current_qty, f.suggested_qty) == (50, 45)
    assert f.daily_gain == D("15.5")
    assert f.estimated and "cost_is_estimate" in f.assumptions


def test_made_as_needed_wins_even_with_big_leftovers():
    f = purchase_finding(make_history([5] * 10, made_once_a_day=False), "bun")
    assert f.reason == "made_as_needed"


def test_puff_runs_out_so_trial_is_costed(sample_history):
    f = purchase_finding(sample_history, "puff")
    assert f.kind == "try_more"
    assert f.ran_out_days == 8
    assert (f.current_qty, f.suggested_qty) == (5, 6)
    assert f.trial_worst_case == D("12") and f.trial_best_case == D("8")
    assert "ran_out_days_understate_demand" in f.assumptions


def test_items_that_keep_are_not_judged_by_this_rule(sample_history):
    assert purchase_finding(sample_history, "biscuit").kind == "not_applicable"


def test_market_days_need_more_history(sample_history):
    f = purchase_finding(sample_history, "bun", "market")
    assert f.kind == "need_more_days" and f.days_used == 2


def test_todays_card_is_the_bun(sample_history):
    best = pick_one(purchase_findings(sample_history))
    assert best is not None and best.item == "bun"


def test_small_gain_means_keep():
    f = purchase_finding(make_history(PROPOSAL, bought=14), "bun")
    assert f.kind == "keep" and f.suggested_qty == 14


def test_no_margin_is_not_judged_here():
    f = purchase_finding(make_history(PROPOSAL, cost="9", price="8"), "bun")
    assert (f.kind, f.reason) == ("not_applicable", "no_margin")


def test_unknown_item_needs_days():
    assert purchase_finding(make_history(PROPOSAL), "samosa").kind == "need_more_days"


def test_no_card_when_nothing_to_act_on():
    assert pick_one([purchase_finding(make_history(PROPOSAL, bought=14), "bun")]) is None


@pytest.mark.parametrize("current, step", [(5, 1), (10, 1), (11, 2), (50, 5)])
def test_trial_step(current, step):
    assert trial_step(current) == step


def test_figures_cover_every_quoted_number(sample_history):
    figs = purchase_finding(sample_history, "bun").figures()
    for key in ("current_qty", "suggested_qty", "unit_cost", "price", "unit_margin", "daily_gain",
                "avg_leftover_cost", "demand_low", "demand_typical", "demand_high"):
        assert key in figs
    assert figs["unit_margin"] == D("3")
