#!/usr/bin/env python3
"""trigger_eval.py — measure whether a skill's `description` actually triggers.

ARIS's known pain: with 80+ skills installed, Claude Code sometimes fails to
invoke the right skill for a query it should handle — and until now the only
lever (the frontmatter `description`) was tuned by pure judgment, with zero
measurement. This tool turns trigger behavior into a number.

MEASURE-ONLY BY DESIGN. It never rewrites a description. Its report is
EVIDENCE for a /meta-optimize proposal (which lands only via the human-gated
/meta-apply) — "a loop can drive, never acquit" applies to description tuning
too.

Supports:
- Live `claude -p` probing (only when invoked directly without `--replay-file`).
- Offline deterministic replay (`--replay-file`) of saved stream-json fixtures
  so full CLI reporting, error-vs-miss separation, near-miss confusions,
  non-trigger negative controls, and invalid-sample rejection can be tested
  without invoking live models.

Usage:
  python3 tools/meta_opt/trigger_eval.py --eval-file tools/meta_opt/trigger_evals.sample.json \\
      [--skills proof-checker,research-lit] [--samples 2] [--model haiku] \\
      [--include-controls] [--skills-dir skills] [--replay-file fixtures.jsonl] \\
      [--out .aris/meta/trigger_report.json] [--timeout 120]

Exit code: 0 on completed run (regardless of rates), 2 on setup/validation error.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------- pure logic

def parse_stream_tool_uses(stream_text: str):
    """Extract (tool_name, tool_input) pairs from `claude -p` stream-json output.

    Each line is a JSON event; assistant events carry message.content lists in
    which tool_use blocks appear. Malformed lines are skipped (the stream can
    interleave non-JSON stderr noise when things go wrong).
    """
    uses = []
    for line in stream_text.splitlines():
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") != "assistant":
            continue
        content = (ev.get("message") or {}).get("content") or []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                uses.append((block.get("name") or "", block.get("input") or {}))
    return uses


def classify(tool_uses, target_skill: str):
    """Classify one probe run: ('trigger'|'confusion'|'miss', detail).

    Trigger: a Skill call for the target (exact id, or a `plugin:target`
    namespaced form — the latter tagged in detail so a namespaced match is
    never silently indistinguishable from an exact one), or a Read of the
    target's SKILL.md.
    Confusion: the FIRST Skill call named a different skill (detail = its name).
    Miss: no skill engagement at all.
    """
    for name, inp in tool_uses:
        if name == "Skill":
            invoked = (inp.get("skill") or "").strip()
            if invoked == target_skill:
                return "trigger", invoked
            # plugin-namespaced form "plugin:skill": a trigger only if the tail
            # equals the target AND the target itself is bare (not namespaced),
            # surfaced distinctly so a human can spot a plugin/bare collision.
            if ":" in invoked and invoked.split(":")[-1] == target_skill \
                    and ":" not in target_skill:
                return "trigger", f"{invoked} (namespaced→{target_skill})"
            return "confusion", invoked
        if name == "Read":
            path = str(inp.get("file_path") or "")
            parts = path.replace("\\", "/").split("/")
            if parts[-3:] == ["skills", target_skill, "SKILL.md"]:
                return "trigger", path
    return "miss", ""


def classify_negative(tool_uses) -> Tuple[str, str]:
    """Classify a non-trigger control (`expect: none`): ('clean_none'|'false_trigger', detail)."""
    for name, inp in tool_uses:
        if name == "Skill":
            invoked = (inp.get("skill") or "").strip()
            if invoked:
                return "false_trigger", invoked
        if name == "Read":
            path = str(inp.get("file_path") or "")
            parts = path.replace("\\", "/").split("/")
            if len(parts) >= 3 and parts[-3] == "skills" and parts[-1] == "SKILL.md":
                return "false_trigger", parts[-2]
    return "clean_none", ""


def validate_eval_data(
    evals: Any,
    *,
    subset: Optional[set] = None,
    skills_dir: Optional[Path] = None,
    include_controls: bool = False,
) -> Tuple[Dict[str, List[str]], List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    """Validate an eval JSON payload; return (targets, near_misses, negatives, errors)."""
    errors: List[str] = []
    if not isinstance(evals, dict):
        return {}, [], [], ["eval file root must be a JSON object"]

    known_skills: Optional[set] = None
    if skills_dir is not None:
        if not skills_dir.is_dir():
            errors.append(f"skills directory not found: {skills_dir}")
        else:
            known_skills = {p.parent.name for p in skills_dir.glob("*/SKILL.md")}

    targets: Dict[str, List[str]] = {}
    for k, v in evals.items():
        if k.startswith("_"):
            continue
        if subset and k not in subset:
            continue
        if not isinstance(k, str) or not k.strip():
            errors.append("skill key must be a non-empty string")
            continue
        if known_skills is not None and k not in known_skills:
            errors.append(f"unknown skill not found in {skills_dir}: {k}")
        if not isinstance(v, list) or not v:
            errors.append(f"skill {k!r} must map to a non-empty list of query strings")
            continue
        bad_q = [i for i, q in enumerate(v) if not isinstance(q, str) or not q.strip()]
        if bad_q:
            errors.append(f"skill {k!r} has invalid/blank query at index(es) {bad_q}")
            continue
        targets[k] = list(v)

    near_misses: List[Dict[str, Any]] = []
    negatives: List[Dict[str, Any]] = []
    if include_controls:
        raw_nm = evals.get("_near_miss_controls")
        if raw_nm is not None:
            if not isinstance(raw_nm, list):
                errors.append("_near_miss_controls must be a list")
            else:
                for idx, item in enumerate(raw_nm):
                    if not isinstance(item, dict) or not isinstance(item.get("query"), str) or not item["query"].strip():
                        errors.append(f"_near_miss_controls[{idx}] missing non-empty query")
                        continue
                    exp = item.get("expected_skill")
                    if not isinstance(exp, str) or not exp.strip():
                        errors.append(f"_near_miss_controls[{idx}] missing expected_skill")
                        continue
                    if known_skills is not None and exp not in known_skills:
                        errors.append(f"_near_miss_controls[{idx}] unknown expected_skill: {exp}")
                        continue
                    if subset and exp not in subset:
                        continue
                    near_misses.append(item)

        raw_neg = evals.get("_negative_controls")
        if raw_neg is not None:
            if not isinstance(raw_neg, list):
                errors.append("_negative_controls must be a list")
            else:
                for idx, item in enumerate(raw_neg):
                    if isinstance(item, str) and item.strip():
                        negatives.append({"query": item, "expected": "none"})
                    elif isinstance(item, dict) and isinstance(item.get("query"), str) and item["query"].strip():
                        negatives.append({"query": item["query"], "expected": "none", "note": item.get("note", "")})
                    else:
                        errors.append(f"_negative_controls[{idx}] must be a non-empty string or object with query")

    if not targets and not near_misses and not negatives and not errors:
        errors.append("no skills or controls selected")
    return targets, near_misses, negatives, errors


def aggregate(records):
    """records: list of {skill, query, outcome, detail} → per-skill summary.

    Probe `error` outcomes are tracked separately from `miss` and excluded from
    the `trigger_rate` denominator (`graded = probes - errors`) so infrastructure
    or CLI failures never disguise themselves as low trigger rates.
    """
    out = {}
    for r in records:
        s = out.setdefault(r["skill"], {
            "probes": 0, "graded": 0, "triggers": 0, "misses": 0,
            "confusion_count": 0, "errors": 0,
            "confusions": {}, "queries": {}, "all_errored": False,
        })
        s["probes"] += 1
        q = s["queries"].setdefault(r["query"], {"trigger": 0, "confusion": 0,
                                                 "miss": 0, "error": 0})
        q[r["outcome"]] += 1
        if r["outcome"] == "trigger":
            s["triggers"] += 1
        elif r["outcome"] == "miss":
            s["misses"] += 1
        elif r["outcome"] == "error":
            s["errors"] += 1
        elif r["outcome"] == "confusion":
            s["confusion_count"] += 1
            s["confusions"][r["detail"]] = s["confusions"].get(r["detail"], 0) + 1
    for s in out.values():
        graded = s["probes"] - s["errors"]
        s["graded"] = graded
        s["all_errored"] = bool(s["probes"] > 0 and graded == 0)
        s["trigger_rate"] = round(s["triggers"] / graded, 3) if graded else None
    return out


def aggregate_negative_controls(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarize non-trigger control outcomes (`clean_none` | `false_trigger` | `error`)."""
    probes = len(records)
    errors = sum(1 for r in records if r["outcome"] == "error")
    false_triggers = sum(1 for r in records if r["outcome"] == "false_trigger")
    clean_none = sum(1 for r in records if r["outcome"] == "clean_none")
    graded = probes - errors
    by_skill: Dict[str, int] = {}
    for r in records:
        if r["outcome"] == "false_trigger" and r.get("detail"):
            by_skill[r["detail"]] = by_skill.get(r["detail"], 0) + 1
    return {
        "probes": probes,
        "graded": graded,
        "clean_none": clean_none,
        "false_triggers": false_triggers,
        "errors": errors,
        "all_errored": bool(probes > 0 and graded == 0),
        "false_trigger_rate": round(false_triggers / graded, 3) if graded else None,
        "false_triggered_skills": by_skill,
    }


def format_report_text(
    summary: Dict[str, Any],
    negative_summary: Optional[Dict[str, Any]] = None,
) -> str:
    """Format a human-readable summary that keeps misses and probe errors separate."""
    lines = [
        "skill                          rate  graded  trig  miss  conf   err  confusions",
    ]
    errored_skills: List[str] = []
    for name, s in sorted(summary.items()):
        conf = ", ".join(
            f"{k}×{v}" for k, v in sorted(s["confusions"].items(), key=lambda kv: -kv[1])
        ) or "-"
        rate = "n/a " if s["trigger_rate"] is None else f"{s['trigger_rate']:.2f}"
        graded = s.get("graded", s["probes"] - s["errors"])
        conf_cnt = s.get("confusion_count", sum(s["confusions"].values()))
        lines.append(
            f"{name:30} {rate}   {graded:5}  {s['triggers']:4}  {s['misses']:4}  "
            f"{conf_cnt:4}  {s['errors']:4}  {conf}"
        )
        if s["errors"] > 0:
            errored_skills.append(f"{name} ({s['errors']}/{s['probes']} errors)")
    if errored_skills:
        lines.append(
            "⚠️  Probe errors separated from misses (excluded from trigger_rate denominator): "
            + ", ".join(errored_skills)
        )
    if negative_summary and negative_summary.get("probes", 0) > 0:
        ns = negative_summary
        ftr = "n/a" if ns["false_trigger_rate"] is None else f"{ns['false_trigger_rate']:.3f}"
        ft_skills = ", ".join(
            f"{k}×{v}" for k, v in sorted(ns["false_triggered_skills"].items(), key=lambda kv: -kv[1])
        ) or "-"
        lines.append(
            f"\nnon-trigger controls: probes={ns['probes']} graded={ns['graded']} "
            f"clean={ns['clean_none']} false_triggers={ns['false_triggers']} "
            f"errors={ns['errors']} false_trigger_rate={ftr} triggered=[{ft_skills}]"
        )
    return "\n".join(lines)


# ------------------------------------------------------------------- probing

# Stateful tools that must never execute during a probe (belt-and-braces on top
# of --permission-mode plan, which already blocks side-effecting tools).
_DENY_TOOLS = ["Bash", "Write", "Edit", "NotebookEdit", "WebFetch"]


# `--max-turns 1` deliberately caps the probe at one turn, so the CLI ends with
# result subtype `error_max_turns` and a NONZERO exit — that is the EXPECTED,
# successful termination for a probe, NOT a failure. Only other errors (auth,
# startup/hook failure, execution error) count as a real error.
_EXPECTED_TERMINATION = "error_max_turns"


def _stream_real_error(stream_text: str) -> bool:
    """True iff the stream carries a genuine terminal error — an `is_error`
    result whose subtype is NOT the expected max-turns cap. Auth/hook failures
    that still emit JSON are caught here so they are graded `error`, never a
    `miss` that would silently corrupt the trigger rate."""
    for line in stream_text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "result" and ev.get("is_error") \
                and ev.get("subtype") != _EXPECTED_TERMINATION:
            return True
    return False


def _stream_has_assistant(stream_text: str) -> bool:
    """True iff the model produced at least one assistant turn — i.e. the probe
    ran far enough to be gradeable (even if it then hit the max-turns cap)."""
    for line in stream_text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            if json.loads(line).get("type") == "assistant":
                return True
        except json.JSONDecodeError:
            continue
    return False


def grade_probe_output(stdout: str, returncode: int, stderr: str = "") -> str:
    """Apply probe-error vs gradeable-output classification to captured process output."""
    if _stream_real_error(stdout):
        raise RuntimeError("claude -p stream carried a terminal error result event")
    if _stream_has_assistant(stdout):
        return stdout                              # gradeable (max-turns cap is fine)
    if returncode != 0:                            # no assistant turn AND failed = real
        raise RuntimeError(
            f"claude -p exited {returncode} with no assistant turn: {stderr.strip()[:300]}"
        )
    return stdout                                  # clean, no tool call → graded miss


def run_probe(query: str, model: str | None, timeout: int, cwd: str) -> str:
    """One `claude -p` probe; returns raw stream-json text. Raises RuntimeError
    on a REAL failure (genuine error event, or nonzero exit with no assistant
    turn at all) so the caller records `error` rather than a rate-corrupting
    `miss`. The expected max-turns termination (nonzero exit + assistant turn
    present) is a normal, gradeable result."""
    cmd = ["claude", "-p", "--output-format", "stream-json", "--verbose",
           "--max-turns", "1", "--permission-mode", "plan",
           "--no-session-persistence", "--disallowed-tools", *_DENY_TOOLS]
    if model:
        cmd += ["--model", model]
    # Allow nesting claude -p inside a Claude Code session (same pattern as the
    # Apache-2.0 source): the CLAUDECODE guard is for interactive terminals.
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
    result = subprocess.run(cmd, input=query, capture_output=True, text=True,
                            env=env, timeout=timeout, cwd=cwd)
    return grade_probe_output(result.stdout, result.returncode, result.stderr)


def _load_replay_fixtures(path: Path) -> Dict[str, List[Dict[str, Any]]]:
    """Load offline replay fixtures mapping query -> list of simulated probe outputs."""
    by_query: Dict[str, List[Dict[str, Any]]] = {}
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        raw = raw.strip()
        if not raw:
            continue
        obj = json.loads(raw)
        if not isinstance(obj, dict) or not isinstance(obj.get("query"), str):
            raise ValueError(f"replay line {lineno} must be a JSON object with string 'query'")
        by_query.setdefault(obj["query"], []).append(obj)
    return by_query


def _run_replayed_probe(query: str, sample_idx: int, fixtures: Dict[str, List[Dict[str, Any]]]) -> str:
    entries = fixtures.get(query)
    if not entries:
        raise RuntimeError(f"replay fixture missing for query: {query[:80]}")
    item = entries[min(sample_idx, len(entries) - 1)]
    if item.get("error"):
        raise RuntimeError(str(item["error"]))
    stdout = str(item.get("stdout") or item.get("stream") or "")
    returncode = int(item.get("returncode", 0))
    stderr = str(item.get("stderr") or "")
    return grade_probe_output(stdout, returncode, stderr)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Measure skill-description trigger rates.")
    ap.add_argument("--eval-file", required=True,
                    help='JSON: {"<skill>": ["query", ...], ...}')
    ap.add_argument("--skills", default="",
                    help="comma-separated subset of skills to probe (default: all in file)")
    ap.add_argument("--skills-dir", default=None,
                    help="optional skills/ directory to validate all target skills exist")
    ap.add_argument("--include-controls", action="store_true",
                    help="also evaluate _near_miss_controls and _negative_controls if present")
    ap.add_argument("--replay-file", default=None,
                    help="offline JSONL stream fixtures (never invokes live claude CLI)")
    ap.add_argument("--samples", type=int, default=3,
                    help="probes per query (trigger behavior is stochastic; the "
                         "default 3 matches the upstream eval — samples=1 is too "
                         "noisy to act on)")
    ap.add_argument("--model", default=None,
                    help="model override for probes (default: claude CLI default). "
                         "NB: trigger behavior is model-dependent — compare like with like.")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--out", default=".aris/meta/trigger_report.json")
    args = ap.parse_args(argv)

    if args.samples < 1:
        print("ERROR: --samples must be >= 1", file=sys.stderr)
        return 2

    try:
        evals = json.loads(Path(args.eval_file).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"ERROR: cannot read eval file: {e}", file=sys.stderr)
        return 2

    subset = {s.strip() for s in args.skills.split(",") if s.strip()}
    skills_dir = Path(args.skills_dir) if args.skills_dir else None
    targets, near_misses, negatives, val_errors = validate_eval_data(
        evals,
        subset=subset or None,
        skills_dir=skills_dir,
        include_controls=args.include_controls,
    )
    if val_errors:
        for err in val_errors:
            print(f"ERROR: invalid eval set: {err}", file=sys.stderr)
        return 2

    replay_fixtures = None
    if args.replay_file:
        try:
            replay_fixtures = _load_replay_fixtures(Path(args.replay_file))
        except (OSError, ValueError, json.JSONDecodeError) as e:
            print(f"ERROR: cannot read replay file: {e}", file=sys.stderr)
            return 2

    records = []
    near_miss_records = []
    negative_records = []

    def probe_once(query: str, sample_idx: int, neutral_cwd: str) -> str:
        if replay_fixtures is not None:
            return _run_replayed_probe(query, sample_idx, replay_fixtures)
        return run_probe(query, args.model, args.timeout, neutral_cwd)

    # Neutral cwd: no project-level .claude/, so probes see exactly the
    # user-level installed corpus — the realistic long list.
    with tempfile.TemporaryDirectory(prefix="trigger-eval-") as neutral_cwd:
        for skill, queries in targets.items():
            for query in queries:
                for s_idx in range(args.samples):
                    try:
                        stream = probe_once(query, s_idx, neutral_cwd)
                        outcome, detail = classify(parse_stream_tool_uses(stream), skill)
                    except (RuntimeError, subprocess.TimeoutExpired) as e:
                        outcome, detail = "error", str(e)[:200]
                    records.append({"skill": skill, "query": query,
                                    "outcome": outcome, "detail": detail})
                    print(f"  [{outcome:9}] {skill} ← {query[:60]!r}"
                          + (f" → {detail}" if outcome in ("confusion", "error") else ""))

        for item in near_misses:
            skill = item["expected_skill"]
            query = item["query"]
            for s_idx in range(args.samples):
                try:
                    stream = probe_once(query, s_idx, neutral_cwd)
                    outcome, detail = classify(parse_stream_tool_uses(stream), skill)
                except (RuntimeError, subprocess.TimeoutExpired) as e:
                    outcome, detail = "error", str(e)[:200]
                rec = {
                    "skill": skill,
                    "query": query,
                    "outcome": outcome,
                    "detail": detail,
                    "control_type": "near_miss",
                    "confusable_with": item.get("confusable_with", []),
                }
                near_miss_records.append(rec)
                records.append({"skill": skill, "query": query,
                                "outcome": outcome, "detail": detail})

        for item in negatives:
            query = item["query"]
            for s_idx in range(args.samples):
                try:
                    stream = probe_once(query, s_idx, neutral_cwd)
                    outcome, detail = classify_negative(parse_stream_tool_uses(stream))
                except (RuntimeError, subprocess.TimeoutExpired) as e:
                    outcome, detail = "error", str(e)[:200]
                negative_records.append({
                    "query": query,
                    "expected": "none",
                    "outcome": outcome,
                    "detail": detail,
                })

    summary = aggregate(records)
    negative_summary = aggregate_negative_controls(negative_records) if negative_records else None
    report = {
        "mode": "offline_replay" if replay_fixtures is not None else "live_probe",
        "model": args.model or ("offline-replay" if replay_fixtures is not None else "cli-default"),
        "samples": args.samples,
        "skills": summary,
        "negative_controls": negative_summary,
        "near_miss_records": near_miss_records,
        "negative_records": negative_records,
        "records": records,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n" + format_report_text(summary, negative_summary))
    print(f"\nreport → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
