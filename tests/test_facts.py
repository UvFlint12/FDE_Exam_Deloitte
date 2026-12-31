import pytest

from app.facts import render, verify

F = {"t1.BOS.score": "76 out of 100", "t1.period": "Oct 2025 to Sep 2026", "t1.BOS.name": "Boston, MA (BOS)",
     "t1.BOS.recommendation": "Strong demand, solve the other limit first"}


@pytest.mark.parametrize("draft", [
    "Boston scores [[t1.BOS.score]] for [[t1.period]].",
    "1. Boston: [[t1.BOS.score]]\n2. No other airport.\n\n1. A second list.",
    "The ranking covers two airports, and one is behind.", "A third reason is the runway.",
    "Boston is rated \"[[t1.BOS.recommendation]]\".", "Boston is not a strong candidate.",
    "波士顿排名第一。"])    # the character for "one" is a word, as in English
def test_clean_drafts_pass(draft):
    assert verify(draft, F) == []


@pytest.mark.parametrize("draft", [
    "Boston scores 99.", "In 2026 it grew.", "[[t1.BOS.rank]] is high.", "Boston handles twice as many.",
    "About forty percent.", "More than half of them.", "Around 1½ hours.", "Boston scores [[t1.BOS",
    "Boston scores t1.BOS.score]]", "", "   ", "Three times that of Portland.", "A third of the flights are late.",
    "A quarter more seats.", "One in five flights is late.", "A tenfold rise.", "It takes fifteen minutes.",
    "It takes ten minutes.", "Two thirds of the seats.", "The score for Boston is\n99. That is final.",
    "Boston scores ⁹⁹.", "Nine in ten flights leave full.", "Two out of three seats are filled.",
    "Traffic will quadruple.", "It grows by a factor of five.", "Traffic has halved.", "It grew by a third.",
    "Five per cent of the flights are late.", "Boston ranks fifth.", "Boston is the second busiest.",
    "Boston comes in third."])
def test_bad_drafts_are_rejected(draft):
    assert verify(draft, F)


@pytest.mark.parametrize("draft", [
    'Boston is rated "Strong candidate".', "Boston is a strong candidate.", "[[t1.BOS.name]] is a possible candidate."])
def test_another_recommendation_than_the_code_gave_is_rejected(draft):
    [problem] = verify(draft, F)
    assert "solve the other limit first" in problem


def test_problem_names_the_unknown_fact():
    assert "t1.BOS.rank" in verify("[[t1.BOS.rank]] is high.", F)[0]


def test_render_fills_slots():
    assert render("Boston: [[t1.BOS.score]].", F) == "Boston: 76 out of 100."


def test_render_does_not_expand_slots_inside_values():
    assert render("[[a]]", {"a": "[[b]]", "b": "secret"}) == "[[b]]"
