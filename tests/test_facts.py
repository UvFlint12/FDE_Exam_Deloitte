import pytest

from app.facts import render, verify

F = {"t1.BOS.score": "76 out of 100", "t1.period": "Oct 2025 to Sep 2026"}


@pytest.mark.parametrize("draft", [
    "Boston scores [[t1.BOS.score]] for [[t1.period]].",
    "1. Boston: [[t1.BOS.score]]\n2. No other airport.",
    "The ranking covers two airports, and one is behind."])
def test_clean_drafts_pass(draft):
    assert verify(draft, F) == []


@pytest.mark.parametrize("draft", [
    "Boston scores 99.", "In 2026 it grew.", "[[t1.BOS.rank]] is high.", "Boston handles twice as many.",
    "About forty percent.", "More than half of them.", "Around 1½ hours.", "Boston scores [[t1.BOS",
    "Boston scores t1.BOS.score]]", "", "   "])
def test_bad_drafts_are_rejected(draft):
    assert verify(draft, F)


def test_problem_names_the_unknown_fact():
    assert "t1.BOS.rank" in verify("[[t1.BOS.rank]] is high.", F)[0]


def test_render_fills_slots():
    assert render("Boston: [[t1.BOS.score]].", F) == "Boston: 76 out of 100."


def test_render_does_not_expand_slots_inside_values():
    assert render("[[a]]", {"a": "[[b]]", "b": "secret"}) == "[[b]]"
