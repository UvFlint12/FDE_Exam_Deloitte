from concurrent.futures import ThreadPoolExecutor
from datetime import date
from time import sleep

import app.limits as limits
from app.limits import Limits


def test_one_question_at_a_time_for_each_user():
    x = Limits(1)
    assert x.start("ann") is None
    assert "previous question" in x.start("ann") and x.start("bob") is None
    x.finish("ann", .01)
    assert x.start("ann") is None


def test_budget_stops_one_user_and_not_the_others():
    x = Limits(.05)
    for used in (.03, .06):    # the second question starts below the budget and ends above it
        assert x.start("ann") is None and round(x.finish("ann", .03), 2) == used
    refusal = x.start("ann")
    assert "$0.05" in refusal and "midnight UTC" in refusal
    assert x.start("bob") is None


def test_budget_starts_again_the_next_day(monkeypatch):
    x = Limits(.05)
    monkeypatch.setattr(limits, "today", lambda: date(2026, 12, 29))
    x.start("ann"), x.finish("ann", 1)
    assert x.start("ann")
    monkeypatch.setattr(limits, "today", lambda: date(2026, 12, 30))
    assert x.start("ann") is None and x.finish("ann", .01) == .01


def test_unknown_cost_is_not_free():
    x = Limits(1)
    x.start("ann")
    assert x.finish("ann", None) == limits.UNKNOWN_COST > 0


def test_many_requests_at_once_start_only_one(monkeypatch):
    x = Limits(1)
    # start() reads the day between its check and its decision, so a pause there lets the others in.
    monkeypatch.setattr(limits, "today", lambda: sleep(.02) or date(2026, 12, 29))
    with ThreadPoolExecutor(20) as pool:
        assert list(pool.map(x.start, ["ann"] * 20)).count(None) == 1
