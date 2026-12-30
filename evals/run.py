"""Asks every question in questions.json, checks the answers with code and compares models.

uv run python -m evals.run --models claude-opus-5-6,claude-haiku-5-5 --repeats 3
"""
import argparse
import hashlib
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from statistics import median
from uuid import uuid4

import truststore
from dotenv import load_dotenv
from langchain_core.callbacks import get_usage_metadata_callback

from app.agent import DEFAULT_MODEL, all_facts, ask, build_graph, for_page, make_model, results
from app.facts import wrong_labels
from evals.wording import evidence_text

FOLDER = Path(__file__).parent
CASES = json.loads((FOLDER / "questions.json").read_text())
PARALLEL = 4    # conversations at a time for each model
KINDS = {"tool not used:": "right_tool", "missing:": "required_facts", "missing caveat:": "caveats",
         "fallback:": "explained"}    # how a problem starts, and the score it lowers


def recommendations(evidence: list[dict]) -> list[list[str]]:
    """Airport name and recommendation, for every airport in the evidence tables."""
    pairs = []
    for table in (e["table"] for e in evidence):
        columns, rows = table["columns"], table["rows"]
        if "Recommendation" in columns:
            pairs += [[row[0], row[columns.index("Recommendation")]] for row in rows]
        else:
            pairs += [list(p) for row in rows if row[0] == "Recommendation" for p in zip(columns[1:], row[1:])]
    return pairs


def check(case: dict, events: list[dict]) -> list[str]:
    """Problems in the last answer. ["unreachable"] means the vendor failed, which is not a wrong answer."""
    answer = events[-1]
    if answer["type"] == "error":
        return ["unreachable"]
    text = answer["text"]
    called = {t["name"] for t in answer["tools"]} | {f"{t['name']}:{a}" for t in answer["tools"] for a in t["args"]}
    problems = ["fallback: no draft passed verify"] if answer["fallback"] else []
    problems += [f"tool not used: {t}" for t in case["tools"] if not any(re.fullmatch(t, c) for c in called)]
    problems += [f"missing: {p}" for p in case["must_include"] if not re.search(p, text, re.I)]
    problems += [f"missing caveat: {p}" for p in case["caveat"] if not re.search(p, text, re.I)]
    problems += [f'must not appear: {p}, found "...{text[max(0, m.start() - 60):m.end() + 40]}..."'
                 for p in case.get("must_not", []) if (m := re.search(p, text, re.I))]
    # Differences from the code name both airports. This finds Claude's own wording, such as "BDL is lower than BDL".
    problems += [f"compares {m[1]} with itself: {m[0]}" for m in
                 re.finditer(r"\b([A-Z]{3})\b(?:(?!\b[A-Z]{3}\b)[^.;,:\n])* than \1\b", text)]
    return problems + wrong_labels(text, recommendations(answer["evidence"]))


def kind(problem: str) -> str:
    """The score that a problem lowers. Everything else that check finds is a false statement."""
    return next((score for start, score in KINDS.items() if problem.startswith(start)), "nothing_false")


def run_case(graph, model: str, case: dict, repeat: int, pause: float = 0) -> dict:
    session, answers = str(uuid4()), []
    for turn in case["turns"]:
        events = list(ask(graph, session, turn))
        answers.append(events[-1])
        if events[-1]["type"] == "error":
            break
    time.sleep(pause)
    n = len(answers)
    messages = graph.get_state({"configurable": {"thread_id": session}}).values.get("messages", [])
    notes = [note for r in map(for_page, results(messages)) for note in r["assumptions"] + r["caveats"]]
    return {"model": model, "case": case["id"], "repeat": repeat, "problems": check(case, events),
            "answers": [a["text"] for a in answers], "evidence": evidence_text(all_facts(messages), notes),
            "labels": recommendations(answers[-1].get("evidence", [])),
            "tools": [a.get("tools", []) for a in answers],
            "seconds": round(sum(a.get("seconds", 0) for a in answers) / n, 1),
            "cost_usd": sum(a.get("cost_usd") or 0 for a in answers) / n,
            "rejected_drafts": sum(a.get("rejected_drafts", 0) for a in answers),
            "fallback": any(a.get("fallback") for a in answers)}


def recheck(run: dict, case: dict) -> dict:
    """Applies the current checks to a saved answer, without asking the model again."""
    if run["problems"] == ["unreachable"]:
        return run
    table = {"columns": ["Airport", "Recommendation"], "rows": run["labels"]}
    answer = {"type": "answer", "text": run["answers"][-1], "tools": run["tools"][-1], "fallback": run["fallback"],
              "evidence": [{"table": table}]}
    return run | {"problems": check(case, [answer])}


def summarize(runs: list[dict]) -> list[dict]:
    table = []
    for model in dict.fromkeys(r["model"] for r in runs):
        mine = [r for r in runs if r["model"] == model]
        done = [r for r in mine if r["problems"] != ["unreachable"]]
        good = sum(not r["problems"] for r in done)
        table.append({
            "model": model, "passed": f"{good} of {len(done)}", "wrong": len(done) - good,
            "rejected_drafts": sum(r["rejected_drafts"] for r in done), "fallbacks": sum(r["fallback"] for r in done),
            "failed_calls": len(mine) - len(done),
            "median_s": median(r["seconds"] for r in done) if done else None,
            "slowest_s": max((r["seconds"] for r in done), default=None),
            "cost_per_answer": sum(r["cost_usd"] for r in done) / len(done) if done else None})
    return table


def show(table: list[dict]) -> None:
    rows = [list(table[0]), *([f"{v:.4f}" if k == "cost_per_answer" and v is not None else str(v)
                               for k, v in row.items()] for row in table)]
    widths = [max(map(len, column)) for column in zip(*rows)]
    for row in rows:
        print("  ".join(cell.ljust(w) for cell, w in zip(row, widths)))


def save(runs: list[dict], path: Path) -> None:
    table = summarize(runs)
    runs = [{k: v for k, v in r.items() if k != "evidence"} for r in runs]    # long, and the tools can give it again
    path.write_text(json.dumps({"summary": table, "runs": runs}, indent=1, ensure_ascii=False) + "\n")
    for r in runs:
        if r["problems"]:
            print(f"{r['model']} {r['case']} #{r['repeat']}: {r['problems']}")
    print(f"\nSaved to {path}\n")
    show(table)


def objections(judge, case: dict, run: dict) -> list[str] | None:
    """What the AI judge has against the wording. None if it did not read the answer: it only reports, so its failure
    stops nothing."""
    if judge is None or run["problems"] == ["unreachable"]:
        return None
    try:
        return judge(case["turns"], run["evidence"], run["answers"][-1])
    except Exception as e:
        logging.warning("The judge did not answer: %s", type(e).__name__)
        return None


def as_target(graph, model: str, judge=None):
    """The same check in the form that LangSmith calls."""
    def target(inputs: dict) -> dict:
        with get_usage_metadata_callback() as usage:
            result = run_case(graph, model, inputs["case"], 1)
        tokens = sum(u["total_tokens"] for u in usage.usage_metadata.values()) / len(result["answers"])
        return result | {"passed": not result["problems"], "tokens": tokens,
                         "wording": objections(judge, inputs["case"], result)}
    return target


def scores(outputs: dict) -> dict:
    """The same check as separate scores in LangSmith. An unreachable model gets none, so it lowers no average."""
    problems = outputs["problems"]
    if problems == ["unreachable"]:
        return {"results": []}
    found, wording = {kind(p) for p in problems}, outputs.get("wording")
    return {"results": [{"key": "passed", "score": int(not problems), "comment": "\n".join(problems)}]
            + [{"key": k, "score": int(k not in found)} for k in (*KINDS.values(), "nothing_false")]
            + ([] if wording is None else
               [{"key": "wording", "score": int(not wording), "comment": "\n".join(wording)}])}


def dataset(client) -> str:
    """The questions as a LangSmith dataset. Its name changes with them, so results never mix with older questions."""
    name = "airport-agent-" + hashlib.sha256((FOLDER / "questions.json").read_bytes()).hexdigest()[:8]
    if not client.has_dataset(dataset_name=name):
        created = client.create_dataset(name)
        client.create_examples(dataset_id=created.id, examples=[{"inputs": {"case": c}} for c in CASES])
    return name


def run_langsmith(models: list[str], repeats: int) -> None:
    from langsmith import Client, evaluate

    client = Client()
    for model in models:
        evaluate(as_target(build_graph(make_model(model)), model), data=dataset(client), evaluators=[scores],
                 client=client, experiment_prefix=model, num_repetitions=repeats, max_concurrency=PARALLEL,
                 disable_evaluator_tracing=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", default=DEFAULT_MODEL, help="comma-separated")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--only", help="run one question by its id, print the answers and save nothing")
    parser.add_argument("--pause", type=float, default=0, help="run one conversation at a time and wait this many "
                        "seconds after each, for an account with a low limit of requests a minute")
    parser.add_argument("--recheck", metavar="FILE", type=Path, help="apply the checks to saved answers, free of cost")
    parser.add_argument("--langsmith", action="store_true", help="run as LangSmith experiments, needs a key")
    args = parser.parse_args()
    if args.recheck:
        cases = {c["id"]: c for c in CASES}
        return save([recheck(r, cases[r["case"]]) for r in json.loads(args.recheck.read_text())["runs"]], args.recheck)
    load_dotenv()
    models = args.models.split(",")
    if args.langsmith:
        truststore.inject_into_ssl()    # as in app/server.py
        return run_langsmith(models, args.repeats)
    cases = [c for c in CASES if args.only in (None, c["id"])]
    if not cases:
        parser.error(f"no question with the id {args.only}")

    pools = []
    for model in models:
        graph, pool = build_graph(make_model(model)), ThreadPoolExecutor(1 if args.pause else PARALLEL)
        pools += [pool.submit(run_case, graph, model, c, n, args.pause)
                  for n in range(1, args.repeats + 1) for c in cases]
    runs = [job.result() for job in pools]

    if args.only:
        for r in runs:
            print(f"--- {r['model']} {r['seconds']} s, problems: {r['problems']}\n" + "\n\n".join(r["answers"]) + "\n")
        return show(summarize(runs))
    path = FOLDER / "results" / f"{date.today()}.json"
    others = json.loads(path.read_text())["runs"] if path.exists() else []
    save([r for r in others if r["model"] not in models] + runs, path)


if __name__ == "__main__":
    main()
