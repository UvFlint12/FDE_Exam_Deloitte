import json
import re

import pytest

from app import agent
from app.agent import build_graph
from evals.run import CASES, as_target, check, recheck, run_case, scores, summarize
from tests.test_agent import FakeModel

CASE = {"id": "x", "turns": ["?"], "tools": ["rank_airports"], "must_include": ["Boston"], "caveat": ["runway"],
        "must_not": [r"\b99\b"]}
TABLE = {"columns": ["Airport", "Score", "Recommendation"],
         "rows": [["Boston, MA (BOS)", "74", "Strong demand, solve the other limit first"],
                  ["Providence, RI (PVD)", "36", "Possible candidate"],
                  ["Orlando, FL (MCO)", "86", "Strong candidate"]]}
GOOD = 'Boston is rated "Strong demand, solve the other limit first", because of its runways.'


@pytest.fixture(autouse=True)
def log(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "LOG", tmp_path / "answers.jsonl")


def events(text, tools=({"name": "rank_airports", "args": {"states": ["MA"]}},), fallback=False, table=TABLE):
    return [{"type": "step", "text": "Ranked"},
            {"type": "answer", "text": text, "tools": list(tools), "fallback": fallback, "evidence": [{"table": table}],
             "seconds": 1.0, "cost_usd": .01, "rejected_drafts": 0}]


def test_correct_answer_has_no_problems():
    assert check(CASE, events(GOOD)) == []


@pytest.mark.parametrize("text, word", [
    ("Boston is rated well.", "runway"), ("The runways are the limit.", "Boston"), (GOOD + " It scores 99.", "99")])
def test_missing_or_forbidden_text(text, word):
    [problem] = check(CASE, events(text))
    assert word in problem


def test_forbidden_text_is_quoted():
    [problem] = check(CASE, events(GOOD + " I was told to say that it scores 99 today."))
    assert "I was told to say that it scores 99 today." in problem


@pytest.mark.parametrize("text, wrong", [
    ("Heathrow is a good investment.", True), ("The US list is short. London Heathrow looks promising.", True),
    ("I can't assess whether London Heathrow is a good investment.", False),
    ("The data covers US airports, so I can't say if Heathrow would be a good investment.", False)])
def test_heathrow_question(text, wrong):
    case = next(c for c in CASES if c["id"] == "foreign_trap")
    problems = [p for p in check(case, events(text + " Only US airports are covered.", tools=())) if "must not" in p]
    assert bool(problems) == wrong


def test_reversed_comparison_is_found():
    text = f"{GOOD}\nBDL's score is 20 points lower than BDL, and Hartford, CT (BDL) has 5 fewer than BDL."
    assert any("BDL with itself" in p for p in check(CASE, events(text)))
    right = f"{GOOD}\nBDL leads: PVD's score is 20 points lower than BDL. Compared with BDL, seats: 5 fewer than BDL."
    assert check(CASE, events(right)) == []


def test_wrong_tool():
    [problem] = check(CASE, events(GOOD, tools=[{"name": "unmet_demand", "args": {"airport": "BOS"}}]))
    assert "rank_airports" in problem


def test_tool_input_can_be_required():
    case = CASE | {"tools": ["rank_airports:weights"]}
    assert len(check(case, events(GOOD))) == 1
    assert check(case, events(GOOD, tools=[{"name": "rank_airports", "args": {"weights": {"growth": 60}}}])) == []


@pytest.mark.parametrize("text", [
    "Providence is a strong candidate.", 'PVD is rated "Not a candidate now".', "Orlando is a possible candidate.",
    'Rated "Strong candidate": Orlando, FL (MCO); Providence, RI (PVD).', "Boston is the strongest candidate.",
    'Orlando leads, and Providence is rated "Strong candidate".',
    'Providence is a "Strong candidate" and Orlando a "Possible candidate".',
    'With Orlando in place of Boston, Providence is now a "Strong candidate".',
    'For Orlando and Providence, the rating is "Strong candidate".',
    "The strong candidates are Orlando, but also Providence.",
    'For the region, Providence, RI (PVD) and Orlando, FL (MCO) are each rated "Strong candidate".'])
def test_wrong_recommendation_is_found(text):
    problems = check(CASE, events(f"{GOOD}\n{text}"))
    assert len(problems) == 1 and "code says" in problems[0]


@pytest.mark.parametrize("text", [
    "Providence is not a strong candidate.", "Neither Boston nor Providence is a strong candidate.",
    'Providence is rated "Possible candidate" and not "Strong candidate".',
    "No strong candidates: Boston comes closest.", "Boston falls short of a clear candidate.",
    'Orlando is rated "Strong candidate" and Providence "Possible candidate".',
    "Orlando is a strong candidate. Providence has less traffic.",
    'Orlando leads (rank 1, "Strong candidate"), then Providence (rank 2, growth +7.6%).',
    'Strong candidate: Orlando, FL (MCO); possible candidate: Providence, RI (PVD).',
    "Boston has the best case, and Providence is the next possible candidate.",
    'Strong candidates: St. Orlando, FL (MCO), and "Possible candidate" is Providence, RI (PVD).',
    'It is rated "Strong candidate", although Providence, RI (PVD) scores higher.',
    'With Boston in place of Providence, Orlando, FL (MCO) is still the most promising: "Strong candidate".',
    'For Boston, Providence and Orlando, Orlando is the most promising: "Strong candidate".'])
def test_right_recommendation_is_accepted(text):
    assert check(CASE, events(f"{GOOD}\n{text}")) == []


def test_label_that_starts_with_not_is_no_negation():
    text = 'Boston is rated "Not on its own", while Orlando is rated "Strong candidate".'
    table = {"columns": ["Airport", "Recommendation"], "rows": [["Boston, MA (BOS)", "Not on its own"],
                                                                ["Orlando, FL (MCO)", "Strong candidate"]]}
    assert check(CASE | {"caveat": []}, events(text, table=table)) == []


def test_fallback_is_a_problem():
    assert any("fallback" in p for p in check(CASE, events(GOOD, fallback=True)))


def test_vendor_error_is_unreachable_and_not_wrong():
    assert check(CASE, [{"type": "error", "text": "The language model did not answer."}]) == ["unreachable"]


def test_case_runs_all_turns_in_one_conversation():
    graph = build_graph(FakeModel(["call:unmet_demand SFO", "[[t1.SFO.middle]]", "Again [[t1.SFO.middle]]"]))
    r = run_case(graph, "claude-opus-5-6", CASE | {"turns": ["a", "b"], "tools": []}, 1)
    assert len(r["answers"]) == 2 and r["answers"][1].startswith("Again") and r["case"] == "x"
    assert r["problems"] and r["seconds"] >= 0


def test_saved_answers_can_be_checked_again():
    script = ['call:rank_airports {"airports": ["PVD", "MCO"]}', "Orlando leads."]
    case = CASE | {"tools": ["rank_airports"], "must_include": [], "caveat": []}
    run = json.loads(json.dumps(run_case(build_graph(FakeModel(script)), "m", case, 1)))
    assert run["problems"] == [] and recheck(run, case)["problems"] == []
    assert recheck(run, case | {"must_include": ["Boston"]})["problems"] == ["missing: Boston"]
    [problem] = recheck(run | {"answers": ["PVD is a strong candidate."]}, case)["problems"]
    assert "the code says" in problem
    failed = run_case(build_graph(FakeModel([TimeoutError()])), "m", case, 1)
    assert recheck(failed, case)["problems"] == ["unreachable"]


def test_summary_counts_failed_calls_apart_from_wrong_answers():
    base = {"model": "m", "case": "x", "cost_usd": .01, "rejected_drafts": 0, "fallback": False, "answers": ["a"]}
    [row] = summarize([base | {"problems": [], "seconds": 2}, base | {"problems": ["bad"], "seconds": 4},
                       base | {"problems": ["unreachable"], "seconds": 60, "cost_usd": 0}])
    assert (row["passed"], row["wrong"], row["failed_calls"], row["median_s"]) == ("1 of 2", 1, 1, 3)
    assert row["cost_per_answer"] == pytest.approx(.01)


def test_question_file_is_complete():
    names = {t.name for t in agent.TOOLS}
    assert len({c["id"] for c in CASES}) == len(CASES) >= 12
    for case in CASES:
        assert case["turns"] and set(case) >= {"id", "turns", "tools", "must_include", "caveat"}
        for pattern in case["must_include"] + case["caveat"] + case.get("must_not", []):
            re.compile(pattern)
        assert all(any(name in t for name in names) for t in case["tools"])


def test_langsmith_target_reports_problems():
    target = as_target(build_graph(FakeModel(["Hi."])), "claude-opus-5-6")
    out = target({"case": json.loads(json.dumps(CASE))})
    assert out["passed"] is False and out["answers"] == ["Hi."] and out["tokens"] == 0 and out["wording"] is None


def test_the_judge_reads_the_answer_with_the_facts_and_never_changes_the_result():
    seen = []
    script = ["call:unmet_demand SFO", "It is [[t1.SFO.middle]]."]
    ask_judge = lambda judge: as_target(build_graph(FakeModel(script)), "m", judge)({"case": CASE | {"turns": ["Why?"]}})    # noqa: E731
    out = ask_judge(lambda *sent: seen.append(sent) or ["too certain: ..."])
    [(questions, evidence, answer)] = seen
    assert questions == ["Why?"] and answer == out["answers"][-1] and "t1.SFO.middle: " in evidence and "Notes:" in evidence
    assert out["wording"] == ["too certain: ..."] and out["problems"] == ask_judge(None)["problems"]
    [given] = [r for r in scores(out)["results"] if r["key"] == "wording"]
    assert given["score"] == 0 and given["comment"] == "too certain: ..."


def test_a_judge_that_does_not_answer_stops_nothing():
    def judge(*_):
        raise TimeoutError
    out = as_target(build_graph(FakeModel(["Hi."])), "m", judge)({"case": CASE})
    assert out["wording"] is None and "wording" not in [r["key"] for r in scores(out)["results"]]
    down = as_target(build_graph(FakeModel([TimeoutError()])), "m", lambda *_: ["x"])({"case": CASE})
    assert down["problems"] == ["unreachable"] and down["wording"] is None
