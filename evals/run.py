"""Asks every question in questions.json, checks the answers with code and compares models.

uv run python -m evals.run --models claude-opus-5-6,claude-haiku-5-5 --repeats 3
"""
import argparse
import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from statistics import median
from uuid import uuid4

from dotenv import load_dotenv

from app.agent import DEFAULT_MODEL, ask, build_graph, make_model

FOLDER = Path(__file__).parent
CASES = json.loads((FOLDER / "questions.json").read_text())
PARALLEL = 4    # conversations at a time for each model

LABELS = {    # recommendation in the evidence table: how an answer may word it
    "Strong candidate": r"(strong|clear)(est)? candidate", "Possible candidate": r"possible candidate",
    "Strong demand, solve the other limit first": r"solve the other limit first",
    "Not on its own": r"not on its own", "Not a candidate now": r"not a candidate now"}
NEGATION = re.compile(r"(\b(no|not|none|neither|nor|never|without|short of|rather than|instead of)\b|n['’]t\b)"
                      r"[^.;:\n]{0,60}$", re.I)


VERB = re.compile(r"\b(is|are|was|were|has|have|had|leads?|ranks?|scores?|comes?)\b", re.I)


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


def wrong_labels(text: str, evidence: list[dict]) -> list[str]:
    """Sentences that give an airport another recommendation than the code did."""
    known, problems = {}, []
    for name, label in recommendations(evidence):    # by code and by city; a what-if can give two labels
        for key in (name[-4:-1], name.split(",")[0]):
            known.setdefault(key, set()).add(label)
    for sentence in re.split(r"(?<=[.!?])(?<!\bSt\.)\s+|\n+", text):
        # Blank out "not on its own": its "not" does not negate the words after it.
        rest = re.sub("not on its own|not a candidate now", lambda m: " " * len(m[0]), sentence, flags=re.I)
        said = sorted((m.start(), label) for label, words in LABELS.items()
                      for m in re.finditer(words, sentence if label.startswith("Not") else rest, re.I)
                      if label.startswith("Not") or not NEGATION.search(rest[:m.start()]))
        found = {name: m.start() for name in known if (m := re.search(rf"\b{re.escape(name)}\b", sentence))}
        for name, place in found.items():
            # "Boston has a strong case, and Portland is a possible candidate": the label is Portland's.
            end = min((p for p in found.values() if p > place and VERB.search(sentence[place:p])),
                      default=len(sentence))
            before = [label for at, label in said if at < place]
            claimed = set([label for at, label in said if place < at < end][:1])
            if before and said[0][0] < min(found.values()):    # "Strong candidates: Orlando, Denver"
                claimed.add(before[-1])
            if claimed and not claimed & known[name]:
                right = " or ".join(sorted(known[name]))
                problems.append(f'{name}: the code says {right}, the answer says "{sentence}"')
                break    # the same sentence would be reported again for the city or the next airport
    return problems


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
    problems += [f"must not appear: {p}" for p in case.get("must_not", []) if re.search(p, text, re.I)]
    # A difference names the airport it compares with, so a reversed pair reads "BDL's score is lower than BDL".
    problems += [f"compares {m[1]} with itself: {m[0]}" for m in
                 re.finditer(r"\b([A-Z]{3})\b(?:(?!\b[A-Z]{3}\b)[^.;,:\n])* than \1\b", text)]
    return problems + wrong_labels(text, answer["evidence"])


def run_case(graph, model: str, case: dict, repeat: int, pause: float = 0) -> dict:
    session, answers = str(uuid4()), []
    for turn in case["turns"]:
        events = list(ask(graph, session, turn))
        answers.append(events[-1])
        if events[-1]["type"] == "error":
            break
    time.sleep(pause)
    n = len(answers)
    return {"model": model, "case": case["id"], "repeat": repeat, "problems": check(case, events),
            "answers": [a["text"] for a in answers],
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
    path.write_text(json.dumps({"summary": table, "runs": runs}, indent=1, ensure_ascii=False) + "\n")
    for r in runs:
        if r["problems"]:
            print(f"{r['model']} {r['case']} #{r['repeat']}: {r['problems']}")
    print(f"\nSaved to {path}\n")
    show(table)


def as_target(graph, model: str):
    """The same check in the form that LangSmith calls."""
    def target(inputs: dict) -> dict:
        result = run_case(graph, model, inputs["case"], 1)
        return result | {"passed": not result["problems"]}
    return target


def run_langsmith(models: list[str], repeats: int) -> None:
    from langsmith import Client, evaluate

    def passed(outputs: dict) -> bool:
        return outputs["passed"]

    client = Client()
    # The name changes with the questions, so an edited set never mixes with older results.
    name = "airport-agent-" + hashlib.sha256((FOLDER / "questions.json").read_bytes()).hexdigest()[:8]
    if not client.has_dataset(dataset_name=name):
        dataset = client.create_dataset(name)
        client.create_examples(dataset_id=dataset.id, examples=[{"inputs": {"case": c}} for c in CASES])
    for model in models:
        evaluate(as_target(build_graph(make_model(model)), model), data=name, evaluators=[passed], client=client,
                 experiment_prefix=model, num_repetitions=repeats, max_concurrency=PARALLEL)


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
