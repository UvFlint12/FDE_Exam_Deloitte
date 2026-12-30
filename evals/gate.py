"""Asks the test questions to the real model and fails when an answer is worse than on main.

uv run python -m evals.gate    needs an Anthropic and a LangSmith key

Exit code: 0 passed, 1 regression, 2 not judged because Claude or LangSmith did not answer.
"""
import argparse
import asyncio
import io
import os
from contextlib import nullcontext, redirect_stdout
from itertools import groupby
from statistics import mean

import truststore
from dotenv import load_dotenv
from langsmith import Client, LangsmithError, evaluate
from langsmith.utils import LangSmithError

from app.agent import DEFAULT_MODEL, build_graph, make_model
from evals.run import CASES, PARALLEL, as_target, dataset, kind, scores

LEVELS = {0: "passes", 1: "misses something", 2: "says something false", None: "not judged"}
EXIT = {"passed": 0, "regression": 1, "not judged": 2}
# Times the value on main, before a warning. A run a few minutes after another one reads the same prompts from the
# cache and costs about a third less, so a smaller limit for the cost would warn for no reason.
MORE_COST, MORE_TIME = 2, 1.5


def level(runs: list[dict]) -> int | None:
    """The result of one question, a key of LEVELS. One false answer is enough, something missing must happen twice."""
    done = [r["problems"] for r in runs if r["problems"] != ["unreachable"]]
    if any(kind(p) == "nothing_false" for problems in done for p in problems):
        return 2
    bad = sum(map(bool, done))
    if bad >= 2:
        return 1
    return 0 if len(done) > 2 * bad else None    # one bad answer needs two good ones


def by_case(runs: list[dict]) -> dict[str, list[dict]]:
    name = lambda r: r["case"]    # noqa: E731
    return {case: list(group) for case, group in groupby(sorted(runs, key=name), name)}


def average(cases: dict[str, list[dict]], key: str) -> float:
    """Each question counts once, also when it was asked three times."""
    return mean(mean(r[key] for r in runs) for runs in cases.values())


def judge(runs: list[dict], base: list[dict] | None, blocks_all: bool) -> dict:
    """Compares with the answers on main. With blocks_all, a question that already failed there blocks too."""
    now, before = by_case(runs), by_case(base or [])
    levels = {case: level(r) for case, r in now.items()}
    old = {case: level(r) for case, r in before.items()}
    allowed = {} if blocks_all else old
    if any(v and v > (allowed.get(case) or 0) for case, v in levels.items()):
        verdict = "regression"
    else:
        verdict = "not judged" if None in levels.values() else "passed"
    result = {"verdict": verdict, "levels": levels, "old": old, "runs": now, "warnings": [],
              "cost": average(now, "cost_usd"), "seconds": average(now, "seconds")}
    if base:
        result |= {"old_cost": average(before, "cost_usd"), "old_seconds": average(before, "seconds")}
        if result["cost"] > MORE_COST * result["old_cost"]:
            result["warnings"].append("Answers cost clearly more than on main.")
        if result["seconds"] > MORE_TIME * result["old_seconds"]:
            result["warnings"].append("Answers are clearly slower than on main.")
    return result


def report(result: dict, name: str, base_name: str | None) -> str:
    """Markdown for the page of the CI run."""
    levels, old = result["levels"], result["old"]
    passed = lambda found: f"{list(found.values()).count(0)} of {len(found)}"    # noqa: E731
    rows = [("Questions passed", passed(levels), passed(old)),
            ("Cost per answer", f"${result['cost']:.4f}", f"${result.get('old_cost', 0):.4f}"),
            ("Seconds per answer", f"{result['seconds']:.1f}", f"{result.get('old_seconds', 0):.1f}")]
    lines = [f"## Evaluation: {result['verdict']}", "", "| | This change | main |", "|---|---|---|"]
    lines += [f"| {title} | {new} | {before if base_name else '-'} |" for title, new, before in rows]
    failed = {case: runs for case, runs in result["runs"].items() if any(r["problems"] for r in runs)}
    if failed:
        lines += ["", "| Question | This change | main | Problems |", "|---|---|---|---|"]
    for case, runs in failed.items():
        found = "; ".join(dict.fromkeys(p for r in runs for p in r["problems"])).replace("|", r"\|").replace("\n", " ")
        bad = sum(bool(r["problems"]) for r in runs)
        before = LEVELS[old[case]] if case in old else "-"
        lines.append(f"| {case} | {LEVELS[levels[case]]}, problem in {bad} of {len(runs)} answers | {before} | {found} |")
    lines += ["", *result["warnings"], f"LangSmith experiment: `{name}`. "
              + (f"Compared with `{base_name}`." if base_name else "There is no earlier run on main to compare with.")]
    return "\n".join(lines) + "\n"


def answers_of(client: Client, project) -> list[dict]:
    async def read():
        found = client.runs.query(project_ids=[str(project.id)], is_root=True, min_start_time=project.start_time,
                                  selects=["OUTPUTS"])
        return [r.outputs async for r in found if r.outputs]
    return asyncio.run(read())


def newest_baseline(client: Client, data: str, model: str) -> tuple[str, list[dict]] | tuple[None, None]:
    """The newest experiment from main that asked every question. A cancelled run is skipped."""
    found = client.list_projects(reference_dataset_name=data, metadata={"branch": "main", "model": model})
    for project in sorted(found, key=lambda p: p.start_time, reverse=True):
        runs = answers_of(client, project)
        if {r["case"] for r in runs} == {c["id"] for c in CASES}:
            return project.name, runs
    return None, None


def run_experiment(client: Client, data: str, model: str, branch: str) -> tuple[str, list[dict]]:
    """Asks every question once, and the failed ones twice more in the same experiment."""
    target = as_target(build_graph(make_model(model)), model)
    options = {"evaluators": [scores], "client": client, "max_concurrency": PARALLEL,
               "disable_evaluator_tracing": True}    # scoring is plain code, and each trace counts toward the free quota
    first = evaluate(target, data=data, experiment_prefix=model, metadata={"branch": branch, "model": model}, **options)
    rows = list(first)
    failed = [row["example"] for row in rows if row["run"].outputs["problems"]]
    if failed:
        rows += evaluate(target, data=failed, experiment=first.experiment_name, num_repetitions=2, **options)
    return first.experiment_name, [row["run"].outputs for row in rows]


def compare(branch: str) -> tuple[str, str]:
    """The verdict and its report."""
    client = Client()
    data = dataset(client)
    base_name, base = newest_baseline(client, data, DEFAULT_MODEL)
    # LangSmith prints a link with the organization's id, and the CI log of a public repository is public.
    with redirect_stdout(io.StringIO()) if os.environ.get("GITHUB_ACTIONS") else nullcontext():
        name, runs = run_experiment(client, data, DEFAULT_MODEL, branch)
    result = judge(runs, base, blocks_all=branch == "main")
    return result["verdict"], report(result, name, base_name)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--branch", default="local", help="saved with the results; those of main are the baseline")
    branch = parser.parse_args(arguments).branch
    load_dotenv()
    truststore.inject_into_ssl()    # as in app/server.py
    try:
        verdict, text = compare(branch)
    except (LangSmithError, LangsmithError) as e:    # the old and the new part of the library
        verdict, text = "not judged", f"## Evaluation: not judged\n\nLangSmith did not answer: {e}\n"
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as f:
            f.write(text)
    return EXIT[verdict]


if __name__ == "__main__":
    raise SystemExit(main())
