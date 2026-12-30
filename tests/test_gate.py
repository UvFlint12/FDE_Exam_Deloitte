import json

import pytest
from langsmith import LangsmithError
from langsmith.utils import LangSmithError

from app.agent import DEFAULT_MODEL
from evals import gate
from evals.gate import judge, level, newest_baseline, report
from evals.run import CASES, kind, scores

MISSING, FALSE, DOWN = ["missing caveat: a|b"], ["must not appear: 99"], ["unreachable"]


def run(problems=(), case="x", tokens=1000, cost=.01, seconds=4):
    return {"case": case, "problems": list(problems), "tokens": tokens, "cost_usd": cost, "seconds": seconds}


@pytest.mark.parametrize("problem, score", [
    ("tool not used: rank_airports", "right_tool"), ("missing: Boston", "required_facts"),
    ("missing caveat: runway", "caveats"), ("fallback: no draft passed verify", "explained"),
    ("must not appear: 99", "nothing_false"), ("compares BDL with itself: BDL is lower than BDL", "nothing_false"),
    ('PVD: the code says Possible candidate, the answer says "..."', "nothing_false")])
def test_every_problem_lowers_its_own_score(problem, score):
    assert kind(problem) == score
    given = {r["key"]: r["score"] for r in scores({"problems": [problem]})["results"]}
    assert given == {"passed": 0, "right_tool": 1, "required_facts": 1, "caveats": 1, "explained": 1,
                     "nothing_false": 1} | {score: 0}


def test_unreachable_model_gets_no_score():
    assert scores({"problems": DOWN})["results"] == []


@pytest.mark.parametrize("problems, expected", [
    ([[]], 0), ([MISSING, [], []], 0), ([MISSING, MISSING, []], 1), ([MISSING] * 3, 1),
    ([FALSE, [], []], 2), ([DOWN, FALSE, DOWN], 2), ([DOWN, [], []], 0),
    ([DOWN] * 3, None), ([], None), ([MISSING, DOWN, DOWN], None), ([MISSING, [], DOWN], None)])
def test_level_of_one_question(problems, expected):
    assert level([run(p) for p in problems]) == expected


@pytest.mark.parametrize("now, before, verdict", [
    ([[]], [[]], "passed"), ([MISSING] * 3, [[]], "regression"), ([MISSING] * 3, [MISSING] * 3, "passed"),
    ([FALSE] * 3, [MISSING] * 3, "regression"), ([MISSING] * 3, None, "regression"), ([DOWN] * 3, [[]], "not judged"),
    ([MISSING] * 3, [DOWN] * 3, "regression")])
def test_verdict_compares_with_main(now, before, verdict):
    assert judge([run(p) for p in now], before and [run(p) for p in before], blocks_all=False)["verdict"] == verdict


def test_old_failure_stays_red_on_main():
    old = [run(MISSING)] * 3
    assert judge(old, old, blocks_all=True)["verdict"] == "regression"


def test_regression_counts_more_than_an_unreachable_model():
    runs = [run(FALSE, "a"), *[run(DOWN, "b")] * 3]
    assert judge(runs, None, blocks_all=False)["verdict"] == "regression"


def test_tokens_and_time_only_warn():
    result = judge([run(tokens=1300, seconds=9)], [run()], blocks_all=False)
    assert result["verdict"] == "passed" and len(result["warnings"]) == 2
    # The cost alone gives no warning, because it halves when the vendor still has the prompts in its cache.
    assert judge([run(tokens=1200, cost=.03, seconds=5)], [run()], blocks_all=False)["warnings"] == []


def test_questions_asked_again_do_not_move_the_average():
    runs = [run(MISSING, "a", tokens=3000)] + [run([], "a", tokens=3000)] * 2 + [run([], "b", tokens=1000)]
    assert judge(runs, None, blocks_all=False)["average"]["tokens"] == 2000


def test_report_names_the_question_and_keeps_the_table_intact():
    runs, base = [run(MISSING)] * 3 + [run(case="y")], [run(), run(case="y")]
    text = report(judge(runs, base, blocks_all=False), "sonnet-1", "sonnet-0")
    assert "regression" in text.splitlines()[0] and "1 of 2" in text and "2 of 2" in text
    [row] = [line for line in text.splitlines() if line.startswith("| x ")]
    assert "misses something, problem in 3 of 3 answers" in row and r"a\|b" in row and row.replace(r"\|", "").count("|") == 5
    assert "no earlier run" in report(judge(runs, None, blocks_all=False), "sonnet-1", None)


def test_the_judge_of_the_wording_only_reports():
    runs = [run(case="a") | {"wording": ['too certain: "It will | pay off." No fact\nsays so.']}, run(case="b") | {"wording": []},
            run(case="c") | {"wording": []}, run(case="d") | {"wording": None}]
    result = judge(runs, [run(case="a")], blocks_all=True)
    text = report(result, "sonnet-1", "sonnet-0")
    assert result["verdict"] == "passed" and "| 2 of 3 | - |" in text
    assert '- a: too certain: "It will | pay off." No fact says so.' in text.splitlines()
    assert "objects" not in report(judge([run()], None, blocks_all=False), "sonnet-1", None)


class FakeClient:
    """Three experiments: the newest one stopped halfway."""

    def list_projects(self, **query):
        assert query["metadata"] == {"branch": "main", "model": DEFAULT_MODEL}
        from types import SimpleNamespace as N
        return [N(id=i, name=f"e{i}", start_time=i) for i in (1, 3, 2)]


def test_baseline_is_the_newest_complete_run(monkeypatch):
    whole = [run(case=c["id"]) for c in CASES]
    saved = {1: whole, 2: whole, 3: whole[:5]}
    monkeypatch.setattr(gate, "answers_of", lambda client, project: saved[project.id])
    assert newest_baseline(FakeClient(), "questions", DEFAULT_MODEL) == ("e2", whole)
    older_format = [{k: v for k, v in r.items() if k != "tokens"} for r in whole]
    saved.update({1: [], 2: older_format})
    assert newest_baseline(FakeClient(), "questions", DEFAULT_MODEL) == (None, None)


@pytest.mark.parametrize("branch, problems, old, code", [
    ("a-change", [], [], 0), ("a-change", FALSE, [], 1), ("a-change", DOWN, [], 2),
    ("a-change", FALSE, FALSE, 0), ("main", FALSE, FALSE, 1)])
def test_exit_code_and_summary(branch, problems, old, code, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(gate, "run_experiment", lambda *a: ("sonnet-1", [run(problems)]))
    monkeypatch.setattr(gate, "newest_baseline", lambda *a: ("sonnet-0", [run(old)]))
    monkeypatch.setattr(gate, "dataset", lambda client: "questions")
    monkeypatch.setattr(gate, "Client", lambda: None)
    monkeypatch.setattr(gate, "load_dotenv", lambda: None)    # keeps the real keys out of the tests
    monkeypatch.setattr(gate.truststore, "inject_into_ssl", lambda: None)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    assert gate.main(["--branch", branch]) == code
    assert (tmp_path / "summary.md").read_text() in capsys.readouterr().out


@pytest.mark.parametrize("error", [LangSmithError, LangsmithError])    # the old and the new part of the library
def test_langsmith_failure_is_not_judged(error, monkeypatch, tmp_path, capsys):
    def refuse(client):
        raise error("Failed to GET /datasets: 403 Forbidden")
    monkeypatch.setattr(gate, "dataset", refuse)
    monkeypatch.setattr(gate, "Client", lambda: None)
    monkeypatch.setattr(gate, "load_dotenv", lambda: None)
    monkeypatch.setattr(gate.truststore, "inject_into_ssl", lambda: None)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    assert gate.main([]) == 2
    text = (tmp_path / "summary.md").read_text()
    assert "Evaluation: not judged" in text and "403 Forbidden" in text and text in capsys.readouterr().out


def test_failed_questions_are_asked_twice_more(monkeypatch):
    from types import SimpleNamespace as N
    calls = []

    class Results(list):
        experiment_name = "sonnet-1"

    def evaluate(target, data, **options):
        calls.append((data, options))
        problems = {"a": [], "b": MISSING} if len(calls) == 1 else {"b": []}
        rows = [{"run": N(outputs=run(p, c)), "example": c} for c, p in problems.items()]
        return Results(rows * options.get("num_repetitions", 1))

    monkeypatch.setattr(gate, "evaluate", evaluate)
    monkeypatch.setattr(gate, "make_model", lambda name: None)
    monkeypatch.setattr(gate, "build_graph", lambda model: None)
    monkeypatch.setattr(gate, "reviewer", lambda model: None)
    name, runs = gate.run_experiment(None, "questions", DEFAULT_MODEL, "main")
    assert name == "sonnet-1" and [r["case"] for r in runs] == ["a", "b", "b", "b"]
    assert calls[0][1]["metadata"] == {"branch": "main", "model": DEFAULT_MODEL}
    assert calls[1][0] == ["b"] and calls[1][1]["experiment"] == "sonnet-1"
    json.dumps(runs)
