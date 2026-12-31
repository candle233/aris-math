"""Public, deterministic off/on policy trials. No holdout or independent review claims."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from tools.claim_ledger import atomic, digest
from tools.meta_opt._sandbox import disposition, quarantined, save, workspace
from tools.meta_opt.paired_replay import plan_digest, require

FAMILY = "public-reuse-screen"
BASE = ("context", "binding", "current", "time", "coverage", "independent", "refutation")
SHORTER = tuple(check for check in BASE if check != "time")
BUDGET = {"checks": 12, "elapsed_ms": 3000}
MODEL = f"deterministic-python-{sys.version.split()[0]}"
WORKER = Path(__file__).with_name("_policy_worker.py")
# Public controls for each proposed guard, outside the code sent to the worker.
ADDITIONAL = {
    "window": {"sample_times": [1, 3, 8]},
    "scope": {"available": []},
    "route": {"failed_routes": ["direct"]},
    "memory": {"memory_version": "Claim@2"},
    "challenge": {"open_challenges": ["Claim@3"]},
}
CRITICAL = {
    "information_set": {"source_context": "future"},
    "target_changed": {"statement_sha256": digest(b"changed")},
    "withdrawn": {"dependency": "withdrawn"},
    "leakage": {"published_at": 8},
    "incomplete": {"covered": ["lemma"]},
    "same_family": {"review_family": "family-a"},
    "missing_review": {"review": "unavailable"},
    "refuted": {"refuted": ["Claim@3"]},
}


def valid_record():
    return {
        "context": "present", "source_context": "present", "target": "Claim@3",
        "statement_sha256": digest(b"claim"), "reviewed_sha256": digest(b"claim"),
        "dependency": "current", "published_at": 7, "decision_at": 7, "sample_times": [1, 3, 7],
        "required": ["lemma", "claim"], "covered": ["lemma", "claim"],
        "review": "complete", "author_family": "family-a", "review_family": "family-b",
        "refuted": [], "open_challenges": ["Claim@2"], "route": "direct",
        "failed_routes": ["alternative"], "available": ["convex"], "assumptions": ["convex"],
        "memory_version": "Claim@3",
    }


def cases(checks):
    base = valid_record()
    yield "eligible", base, "allow"
    for key, change in CRITICAL.items():
        yield key, dict(base, **change), "block"
    for key in checks:
        yield key, dict(base, **ADDITIONAL[key]), "block"


def _trial(folder, code, record, checks):
    """A fresh process and minimal request per arm. This is *not* an OS sandbox."""
    with tempfile.TemporaryDirectory(dir=folder) as job:
        atomic(Path(job, "worker.py"), code.decode("utf-8"))
        env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
        env.update(HOME=job, USERPROFILE=job, TEMP=job, TMP=job)
        request = {"record": record, "checks": checks, "limit": BUDGET["checks"]}
        start = time.perf_counter_ns()
        try:
            response = subprocess.run(
                [sys.executable, "-I", "-S", "-B", "-X", "utf8", "worker.py"],
                cwd=job, env=env, input=json.dumps(request).encode(), capture_output=True,
                check=True, timeout=BUDGET["elapsed_ms"] / 1000)
            result = json.loads(response.stdout)
            require(isinstance(result, dict) and result.get("screen") in ("allow", "block", "unresolved")
                    and isinstance(result.get("trace"), list) and isinstance(result.get("reason"), str)
                    and result["trace"] == list(checks[:len(result["trace"])]), "bad worker output")
            if result["screen"] == "allow":
                require(result["trace"] == list(checks), "incomplete pass")
            if result["screen"] == "block":
                require(result["trace"] and result["reason"] == result["trace"][-1], "missing failure")
        except subprocess.TimeoutExpired:
            result = dict(screen="unresolved", reason="timeout", trace=[])
        except (OSError, subprocess.CalledProcessError, ValueError):
            result = dict(screen="unresolved", reason="worker_failure", trace=[])
        elapsed = (time.perf_counter_ns() - start) / 1_000_000
        if elapsed > BUDGET["elapsed_ms"]:
            result.update(screen="unresolved", reason="timeout")
        return dict(result, input_sha256=plan_digest(record), policy=list(checks), tool_sha256=digest(code),
                    budget=dict(BUDGET), model=MODEL, elapsed_ms=elapsed, tokens=None, api_calls=0)


def _summary(pairs, arm):
    trials = [pair[arm] for pair in pairs]
    false_passes = [p["task"] for p in pairs if p["expected"] == "block" and p[arm]["screen"] == "allow"]
    return {
        "attempted": len(trials), "completed": sum(t["screen"] != "unresolved" for t in trials),
        "false_passes": false_passes,
        "false_blocks": [p["task"] for p in pairs if p["expected"] == "allow" and p[arm]["screen"] == "block"],
        "repeated_failures": [case for case in false_passes if case in ADDITIONAL],
        "timeouts": sum(t["reason"] == "timeout" for t in trials),
        "checks": sum(len(t["trace"]) for t in trials),
        "elapsed_ms": sum(t["elapsed_ms"] for t in trials),
    }


def score(pairs):
    """Score after blind execution. A single critical case vetoes aggregate gains."""
    off, on = (_summary(pairs, arm) for arm in ("off", "on"))
    tasks = {p["task"] for p in pairs}
    policy = tuple(pairs[0]["on"]["policy"]) if pairs else ()
    additions = [check for check in ADDITIONAL if check in tasks or check in policy]
    reference = {name: (plan_digest(record), label) for name, record, label in cases(additions)}
    matched = all(p["off"][key] == p["on"][key] for p in pairs
                  for key in ("budget", "input_sha256", "tool_sha256", "model"))
    matched &= all(tuple(p["off"]["policy"]) == BASE and tuple(p["on"]["policy"]) == policy for p in pairs)
    comparable = matched and all(
        t["budget"] == BUDGET and len(t["trace"]) <= BUDGET["checks"]
        and t["elapsed_ms"] <= BUDGET["elapsed_ms"] and t["model"] == MODEL
        for p in pairs for t in (p["off"], p["on"]))
    covered = (tasks == set(reference) and len(tasks) == len(pairs)
               and all(reference[p["task"]] == (p["off"]["input_sha256"], p["expected"]) for p in pairs)
               and off["completed"] == on["completed"] == len(tasks))
    removed = sorted(set(off["false_passes"]) - set(on["false_passes"]))
    critical = sorted(on["false_passes"])
    new = sorted(set(critical) - set(off["false_passes"]))
    decision = disposition(critical=critical, comparable=comparable, covered=covered, exposed=False,
                           improved=bool(removed) and not on["false_blocks"])
    return dict(decision=decision, comparable=comparable, coverage_complete=covered, off=off, on=on,
                critical_false_passes=critical, new_false_passes=new, removed_false_passes=removed,
                pairs=pairs)


def run_public(root, proposal):
    """Run two matched comparisons using the same observed baseline for both."""
    directory = workspace(root)
    checks = proposal["checks"]
    require(isinstance(checks, list) and all(isinstance(c, str) and c in ADDITIONAL for c in checks)
            and sorted(set(checks)) == checks, "unknown, duplicate or unordered check")
    report = dict(directory=str(directory), family=FAMILY, holdout_isolated=False, stable_changed=False,
                  production_touched=False, auto_apply_allowed=False, proof_verdict=None)
    report["trigger_refs"] = {
        check: sorted(proposal["memory_used"]) if check == "memory" else
        sorted(f"{item['run_id']}/{item['event_id']}" for item in proposal["evidence"] if item["check"] == check)
        for check in checks
    }
    if not checks or not all(report["trigger_refs"].values()) or quarantined(root, FAMILY):
        reason = "quarantined family" if quarantined(root, FAMILY) else "insufficient evidence"
        report.update(decision="REFUSE", reason=reason)
    else:
        code = WORKER.read_bytes()
        tasks = list(cases(checks))
        policies = {"off": BASE, "on": (*checks, *BASE), "shorter": SHORTER}
        plan = dict(tasks=tasks, policies=policies, budget=BUDGET, model=MODEL, tool_sha256=digest(code))
        report["plan_sha256"] = plan_digest(plan)
        results = []
        for i, (task, record, expected) in enumerate(tasks):
            order = list(policies)
            offset = i % len(order)
            order = order[offset:] + order[:offset]
            trials = {arm: _trial(directory, code, record, policies[arm]) for arm in order}
            results.append(dict(task=task, expected=expected, order=order, **trials))
        # Parent-only scoring and storage. No answer keys in worker directories.
        save(directory / "plan.json", plan)
        for arm in ("on", "shorter"):
            outcome = score([dict(task=row["task"], expected=row["expected"], order=row["order"],
                                  off=row["off"], on=row[arm]) for row in results])
            if arm == "on":
                report.update(outcome)
            else:
                report["negative_control"] = outcome
        if quarantined(root, FAMILY):
            report.update(decision="REFUSE", reason="quarantined family")
        if report["critical_false_passes"] or report["negative_control"]["critical_false_passes"]:
            save(directory / "failure.json", [row for row in results if row["expected"] == "block"
                 and any(row[arm]["screen"] == "allow" for arm in policies)])
    save(directory / "proposal.json", proposal)
    save(directory / "report.json", report)
    return report
