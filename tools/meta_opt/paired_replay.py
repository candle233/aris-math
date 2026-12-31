#!/usr/bin/env python3
"""Collect and compare held-out memory-off/on outcomes. Never applies changes."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

ARMS = ("off", "on")
RESULTS = ("proved", "counterexample")
COSTS = ("tokens", "elapsed_ms")
RESULT_FIELDS = "task session tool_status research_result workflow_complete tokens elapsed_ms"
ERROR_METRICS = {"unresolved", "workflow_incomplete", "false_pass", "false_block", "repeated_misuse"}


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def fields(obj: dict, names: str) -> None:
    require(isinstance(obj, dict) and obj.keys() == set(names.split()), f"expected fields: {names}")


def identifier(value: str) -> None:
    require(isinstance(value, str) and value and not any(c.isspace() for c in value),
            "expected a nonempty identifier without whitespace")


def identifiers(values: list) -> None:
    require(isinstance(values, list), "expected an array of identifiers")
    for value in values:
        identifier(value)
    require(len(values) == len(set(values)), "duplicate identifier")


def validate_budget(budget: dict) -> None:
    fields(budget, "tokens elapsed_ms")
    for value in budget.values():
        require(type(value) is int and value > 0, "budget limits must be positive integers")


def validate_plan(plan: dict) -> None:
    fields(plan, "study model budget development_tasks memory_records holdout")
    identifier(plan["study"])
    identifier(plan["model"])
    validate_budget(plan["budget"])
    development = plan["development_tasks"]
    identifiers(development)
    records, tasks = plan["memory_records"], plan["holdout"]
    require(isinstance(records, dict) and records, "missing memory snapshot")
    require(isinstance(tasks, dict) and tasks, "empty holdout")
    require(not set(development).intersection(tasks), "holdout overlaps development tasks")
    for key, record in records.items():
        identifier(key)
        fields(record, "source_task check mistake")
        for value in record.values():
            identifier(value)
        require(record["source_task"] in development, "memory source outside development set")
    for task, case in tasks.items():
        identifier(task)
        fields(case, "family expected repeat_of")
        identifier(case["family"])
        require(case["expected"] in RESULTS, "missing adjudicated research result")
        if case["repeat_of"] is not None:
            identifier(case["repeat_of"])
            require(case["repeat_of"] in records, "unknown prior record")


def validate_result(row: dict) -> None:
    identifier(row["task"])
    identifier(row["session"])
    require(row["tool_status"] in ("success", "failure", "timeout", "unused"), "invalid tool_status")
    require(row["research_result"] in (*RESULTS, "unresolved"), "invalid research_result")
    require(type(row["workflow_complete"]) is bool, "workflow_complete must be boolean")
    for key in COSTS:
        require(type(row[key]) is int and row[key] >= 0, f"invalid {key}")


def validate_runs(rows: list[dict]) -> None:
    """Ordinary research has no gold answers and stays outside replay scoring."""
    seen = set()
    for row in rows:
        fields(row, "run_id family " + RESULT_FIELDS)
        validate_result(row)
        identifier(row["family"])
        identifier(row["run_id"])
        require(row["run_id"] not in seen, "duplicate run_id")
        seen.add(row["run_id"])


def plan_digest(plan: dict) -> str:
    canonical = json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_outcomes(plan: dict, rows: list[dict]) -> dict:
    """Validate even partial logs, so recording the first arm is possible."""
    validate_plan(plan)
    pinned = any(isinstance(row, dict) and "plan_sha256" in row for row in rows)
    expected_digest = plan_digest(plan)
    pairs = defaultdict(dict)
    sessions = set()
    records = plan["memory_records"]
    known_mistakes = {r["mistake"] for r in records.values()}
    for row in rows:
        if pinned:
            require(isinstance(row, dict) and row.get("plan_sha256") == expected_digest,
                    "changed study plan or mixed pinned and unpinned rows")
            row = {key: value for key, value in row.items() if key != "plan_sha256"}
        fields(row, "study memory model budget checks cited_records prior_mistakes " + RESULT_FIELDS)
        validate_result(row)
        task, arm, session = row["task"], row["memory"], row["session"]
        require(task in plan["holdout"], "task outside holdout")
        require(arm in ARMS, "memory must be off or on")
        require(arm not in pairs[task], f"{task}: duplicate {arm} arm")
        require(session not in sessions, "each arm requires a fresh session")
        sessions.add(session)
        validate_budget(row["budget"])
        for key in ("study", "model", "budget"):
            require(row[key] == plan[key], f"{task}: mismatched {key}")
        for key in COSTS:
            require(row[key] <= row["budget"][key], f"{task}: over-budget {key}")
        for key in ("checks", "cited_records", "prior_mistakes"):
            identifiers(row[key])
        require(set(row["prior_mistakes"]) <= known_mistakes, "unknown prior mistake")
        require(arm == "on" or not row["cited_records"], "memory-off arm cited memory")
        for record_id in row["cited_records"]:
            require(record_id in records, "unknown cited record")
            require(records[record_id]["check"] in row["checks"], "cited check absent from trace")
        pairs[task][arm] = row
    return pairs


def observations(case: dict, records: dict, row: dict) -> dict:
    """A missing denominator contributes no observation, never a zero error."""
    expected, actual = case["expected"], row["research_result"]
    complete = row["workflow_complete"]
    values = {
        "unresolved": int(actual == "unresolved"),
        "workflow_incomplete": int(not complete),
        "false_pass": int(actual == "proved") if expected == "counterexample" else None,
        "false_block": int(actual == "counterexample") if expected == "proved" else None,
        "repeated_misuse": None,
    }
    if case["repeat_of"] is not None:
        mistake = records[case["repeat_of"]]["mistake"]
        values["repeated_misuse"] = int(mistake in row["prior_mistakes"])
    for key in COSTS:
        values[f"{key}_per_attempt"] = row[key]
        values[f"{key}_per_completed_run"] = row[key] if complete else None
    return values


def compare_family(tasks: list[str], pairs: dict, plan: dict) -> dict:
    metrics = defaultdict(lambda: {"off": [], "on": []})
    trace = []
    for task in tasks:
        case, pair = plan["holdout"][task], pairs[task]
        for arm in ARMS:
            for name, value in observations(case, plan["memory_records"], pair[arm]).items():
                metrics[name][arm].append(value)

        effects = []
        for record_id in sorted(pair["on"]["cited_records"]):
            prior = plan["memory_records"][record_id]
            check = prior["check"]
            before, after = pair["off"]["checks"], pair["on"]["checks"]
            old = before.index(check) + 1 if check in before else None
            new = after.index(check) + 1
            effects.append({"record": record_id, "source_task": prior["source_task"], "check": check,
                            "off_position": old, "on_position": new, "changed": old != new})
        trace.append({"task": task, "effects": effects, "expected": case["expected"],
                      "repeat_of": case["repeat_of"],
                      **{arm: {k: pair[arm][k] for k in (
                          "session", "checks", "tool_status", "research_result", "workflow_complete",
                          "prior_mistakes", "tokens", "elapsed_ms")} for arm in ARMS}})

    changed = {trial["task"]: {e["record"] for e in trial["effects"] if e["changed"]}
               for trial in trace}
    report = {"pairs": len(tasks), "metrics": {}, "trace": trace,
              "regressions": [], "reductions": [], "missing_denominators": [],
              "unattributed": {}}
    for name, raw in metrics.items():
        summary, means = {}, {}
        for arm in ARMS:
            scored = [x for x in raw[arm] if x is not None]
            total, n = sum(scored), len(scored)
            summary[arm] = {"numerator": total, "denominator": n, "value": total / n if n else None}
            if n:
                means[arm] = Fraction(total, n)

        # Per-case quality regressions must not disappear in net improvements.
        # Costs are compared by arm means, retaining failed attempts separately.
        changes = [(task, on - off) for task, off, on in zip(tasks, raw["off"], raw["on"])
                   if off is not None and on is not None]
        reductions = [task for task, delta in changes if delta < 0]
        if name in ERROR_METRICS:
            summary["new"] = [task for task, delta in changes if delta > 0]
            summary["removed"] = reductions
        summary["on_minus_off"] = float(means["on"] - means["off"]) if len(means) == 2 else None
        report["metrics"][name] = summary
        if len(means) != 2:
            report["missing_denominators"].append(name)
        elif means["on"] > means["off"] or summary.get("new"):
            report["regressions"].append(name)
        elif means["on"] < means["off"]:
            report["reductions"].append(name)
            # A citation on an unrelated pair cannot explain this reduction.
            unexplained = [task for task in reductions if not changed[task] or (
                name == "repeated_misuse" and plan["holdout"][task]["repeat_of"] not in changed[task]
            )]
            if unexplained:
                report["unattributed"][name] = unexplained
    return report


def assess(plan: dict, rows: list[dict]) -> dict:
    pairs = validate_outcomes(plan, rows)
    families = defaultdict(list)
    for task, case in sorted(plan["holdout"].items()):
        require(set(pairs[task]) == set(ARMS), f"{task}: missing paired outcome")
        families[case["family"]].append(task)
    results = {family: compare_family(tasks, pairs, plan) for family, tasks in sorted(families.items())}
    if any(r["regressions"] for r in results.values()):
        status = "regression"
    elif any(r["missing_denominators"] for r in results.values()):
        status = "insufficient_coverage"
    elif any(r["unattributed"] for r in results.values()):
        status = "unattributed"
    elif any(r["reductions"] for r in results.values()):
        status = "candidate_gain"
    else:
        status = "unchanged"
    return {"study": plan["study"], "model": plan["model"], "budget": plan["budget"],
            "plan_sha256": plan_digest(plan), "plan_pinned_at_recording": all("plan_sha256" in r for r in rows),
            "families": results, "status": status, "auto_apply_allowed": False}


def unique_fields(items: list[tuple]) -> dict:
    data = dict(items)
    require(len(items) == len(data), "duplicate JSON key")
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command, help_text in [
        ("observe", "record one ordinary research run from stdin"),
        ("record", "record one adjudicated study arm from stdin"),
        ("assess", "compare all registered tasks and emit a JSON report"),
    ]:
        action = sub.add_parser(command, help=help_text)
        if command != "observe":
            action.add_argument("plan", type=Path, help="frozen study plan (JSON)")
        action.add_argument("outcomes", type=Path, help="private outcome ledger (JSONL)")
    args = parser.parse_args()
    try:
        if args.command != "observe":
            plan = json.loads(args.plan.read_bytes(), object_pairs_hook=unique_fields)
        raw = args.outcomes.read_bytes() if args.outcomes.exists() else b""
        rows = [json.loads(line, object_pairs_hook=unique_fields)
                for line in raw.splitlines() if line.strip()]
        if args.command == "assess":
            report = assess(plan, rows)
        else:
            row = json.load(sys.stdin.buffer, object_pairs_hook=unique_fields)
            if args.command == "record":
                require(isinstance(row, dict) and "plan_sha256" not in row, "supply an unpinned arm object")
                row["plan_sha256"] = plan_digest(plan)
            rows.append(row)
            if args.command == "observe":
                validate_runs(rows)
            else:
                validate_outcomes(plan, rows)
            args.outcomes.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            newline = "\n" if raw and not raw.endswith(b"\n") else ""
            with args.outcomes.open("a", encoding="utf-8") as ledger:
                ledger.write(newline + json.dumps(row, sort_keys=True) + "\n")
            return 0
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, sort_keys=True))
    return int(report["status"] not in ("candidate_gain", "unchanged"))


if __name__ == "__main__":
    os.umask(0o077)
    raise SystemExit(main())
