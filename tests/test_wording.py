from types import SimpleNamespace

import pytest

from evals.wording import GUIDE, Problem, Review, compare, evidence_text, review

WRONG = Problem(sentence="Boston will pay off.", why="No fact is about returns.", kind="unsupported conclusion")
MINOR = Problem(sentence="Boston leads.", why="It could name the region.", kind="minor")
ARGUMENTS = ["Why Boston?"], evidence_text({"t1.BOS.score": "74 out of 100"}, ["Costs are not covered."]), "It leads."


def judge(*readings):
    """A stand-in that gives one prepared review per reading and keeps what it was sent."""
    left, sent = list(readings), []
    return SimpleNamespace(invoke=lambda messages: sent.append(messages) or Review(problems=left.pop(0)), sent=sent)


def test_an_objection_counts_only_when_every_reading_has_one():
    [found] = review(judge([WRONG], [WRONG], [WRONG]), 3, *ARGUMENTS)
    assert found == 'unsupported conclusion: "Boston will pay off." No fact is about returns.'
    assert review(judge([WRONG], []), 3, *ARGUMENTS) == []    # and it saves the third reading
    assert review(judge([WRONG]), 1, *ARGUMENTS)


def test_a_minor_remark_is_no_objection():
    assert review(judge([MINOR]), 1, *ARGUMENTS) == []
    assert len(review(judge([MINOR, WRONG]), 1, *ARGUMENTS)) == 1


def test_the_judge_sees_the_question_the_facts_the_notes_and_the_answer():
    j = judge([])
    review(j, 1, *ARGUMENTS)
    [[guide, sent]] = j.sent
    for part in ("Why Boston?", "t1.BOS.score: 74 out of 100", "Costs are not covered.", "It leads."):
        assert part in sent.content
    assert guide.content == GUIDE and "Late departures are" in GUIDE    # what the tools told the agent


@pytest.mark.parametrize("missed, wrongly_flagged, enough", [(0, 0, True), (2, 1, True), (3, 0, False), (0, 2, False)])
def test_rule_for_using_a_judge(missed, wrongly_flagged, enough):
    graded = [{"grade": "bad"}] * 12 + [{"grade": "good"}] * 12
    objections = [[]] * missed + [["x"]] * (12 - missed) + [["x"]] * wrongly_flagged + [[]] * (12 - wrongly_flagged)
    result = compare(graded, objections)
    assert result == {"caught": f"{12 - missed} of 12", "wrongly_flagged": f"{wrongly_flagged} of 12",
                      "good_enough": enough}
