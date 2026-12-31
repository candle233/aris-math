"""Privacy, independent outcome axes and matched memory replay controls."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tools.meta_opt.log_event import records
from tools.meta_opt.paired_replay import assess
from tools.meta_opt.skill_hygiene import _parse_events

ROOT = Path(__file__).resolve().parents[1]
META = ROOT / "tools" / "meta_opt"
PLAN = META / "examples" / "two_state_plan.json"
OUTCOMES = META / "examples" / "two_state_outcomes.jsonl"
FAMILY = "two-state-finance"
TS = "2026-01-02T03:04:05Z"


@pytest.mark.parametrize(("tool", "kind"), [
    ("Bash", "tool_call"),
    ("Skill", "skill_invoke"),
    ("mcp__codex__codex", "codex_call"),
    ("mcp__codex__codex-reply", "codex_call"),
    ("mcp__private__custom", "tool_call"),
])
def test_tool_kind_never_masks_failure(tool, kind):
    for hook, status in (("PostToolUse", "success"), ("PostToolUseFailure", "failure")):
        project, shared = records({
            "hook_event_name": hook, "tool_name": tool, "session_id": "private-session",
            "tool_input": {"args": "sensitive", "command": "sensitive", "file_path": "sensitive",
                           "prompt": "sensitive", "skill": "private-skill"},
            "tool_response": "sensitive", "error": "sensitive",
        }, TS)
        assert set(shared) == {"day", "event", "tool", "tool_status", "tool_kind"}
        assert "private" not in json.dumps(shared)
        for row in (project, shared):
            assert "sensitive" not in json.dumps(row)
            assert row["tool_kind"] == kind
            assert row["tool_status"] == status
            assert (row["event"] == "tool_failure") == (status == "failure")


@pytest.mark.parametrize("prompt", ["sensitive", "/private-skill sensitive"])
def test_prompt_content_is_never_logged(prompt):
    project, shared = records({"hook_event_name": "UserPromptSubmit", "prompt": prompt}, TS)
    assert "sensitive" not in json.dumps([project, shared])
    assert set(shared) == {"day", "event"}


def test_real_hook_and_readiness_count_attempts_once(tmp_path):
    git_bash = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/bin/bash.exe"
    bash = str(git_bash) if git_bash.exists() else shutil.which("bash")
    if not bash:
        pytest.skip("Bash required for hook integration")
    home, project = tmp_path / "home", tmp_path / "private project"
    env = dict(os.environ, HOME=str(home), CLAUDE_PROJECT_DIR=str(project))
    path = Path(".aris/meta/events.jsonl")

    def run(script, payload=""):
        return subprocess.run([bash, f"tools/meta_opt/{script}"], input=payload, cwd=ROOT, env=env,
                              text=True, encoding="utf-8", capture_output=True, check=True).stdout

    run("log_event.sh", "malformed")
    run("log_event.sh", "[]")
    assert not (home / path).exists()
    for i in range(5):
        run("log_event.sh", json.dumps({
            "hook_event_name": "PostToolUseFailure" if i % 2 == 0 else "PostToolUse",
            "session_id": "private-session", "tool_name": "Skill",
            "tool_input": {"args": "sensitive" * 30000, "skill": "proof-checker"},
        }))
    assert _parse_events(project / path) == (1, {"proof-checker": 5})
    assert "5 skill attempts" in run("check_ready.sh")
    (project / path).with_name(".last_optimize").write_text("2000-01-01T00:00:00Z", encoding="utf-8")
    assert "5 skill attempts" in run("check_ready.sh")
    env["CLAUDE_PROJECT_DIR"] = env["HOME"]
    run("log_event.sh", json.dumps({"hook_event_name": "SessionStart", "model": "private-model"}))
    shared = (home / path).read_text(encoding="utf-8")
    assert len(shared.splitlines()) == 6
    assert all(word not in shared for word in ("private", "sensitive", "proof-checker"))


@pytest.fixture
def study():
    return json.loads(PLAN.read_bytes()), [json.loads(row) for row in OUTCOMES.read_bytes().splitlines()]


def cli(*args, row=None):
    return subprocess.run([sys.executable, META / "paired_replay.py", *args], text=True,
                          capture_output=True, input=json.dumps(row) if row else None)


def test_observe_ordinary_research_keeps_all_three_dimensions(tmp_path):
    ledger = tmp_path / "runs.jsonl"
    row = {"session": "session-a", "task": "claim@1", "run_id": "r1", "family": "analysis",
           "tool_status": "timeout", "research_result": "counterexample", "workflow_complete": False,
           "tokens": 52, "elapsed_ms": 4000}
    assert cli("observe", ledger, row=row).returncode == 0
    assert cli("observe", ledger, row=row).returncode == 2
    assert json.loads(ledger.read_bytes()) == row


def test_two_state_payoff_and_measurability_are_independent(study):
    plan, rows = study
    increments, position = (-1, 1), (-1, 1)
    assert [x * y for x, y in zip(position, increments)] == [1, 1]
    for task, partition in (("market-a", [[0, 1]]), ("market-b", [[0], [1]])):
        feasible = all(len({position[i] for i in atom}) == 1 for atom in partition)
        expected = "proved" if feasible else "counterexample"
        assert plan["holdout"][task]["expected"] == expected
    report = assess(plan, rows)
    assert report == assess(plan, rows[::-1])
    assert report["status"] == "candidate_gain"
    assert not report["auto_apply_allowed"]
    family = report["families"][FAMILY]
    metrics = family["metrics"]
    assert family["pairs"] == 2
    assert metrics["repeated_misuse"]["removed"] == ["market-a"]
    assert metrics["false_pass"]["off"] == {"numerator": 1, "denominator": 1, "value": 1}
    assert metrics["false_block"]["on"] == {"numerator": 0, "denominator": 1, "value": 0}
    assert metrics["unresolved"]["off"]["denominator"] == 2
    assert family["trace"][0]["effects"] == [{
        "record": "adaptedness@1", "check": "measurability", "source_task": "training-market",
        "off_position": 2, "on_position": 1, "changed": True,
    }]


def test_record_and_assess_commands_reject_missing_and_duplicate_trials(tmp_path, study):
    plan, rows = study
    ledger = tmp_path / "trials.jsonl"
    for row in rows:
        assert cli("assess", PLAN, ledger).returncode == 2
        proc = cli("record", PLAN, ledger, row=row)
        assert proc.returncode == 0, proc.stderr
    assert cli("record", PLAN, ledger, row=rows[0]).returncode == 2
    proc = cli("assess", PLAN, ledger)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == {**assess(plan, rows), "plan_pinned_at_recording": True}


@pytest.mark.parametrize(("key", "value"), [
    ("model", "other"), ("budget", {"tokens": 900, "elapsed_ms": 10000}),
    ("workflow_complete", "false"), ("session", "market-a-off"), ("elapsed_ms", -1),
    ("tokens", 1001), ("tokens", False), ("study", "other"), ("task", "training-market"),
    ("research_result", "success"), ("cited_records", ["missing"]), ("checks", ["payoff"]),
    ("prior_mistakes", ["unknown"]), ("prompt", "private"),
])
def test_replay_rejects_invalid_or_unmatched_observations(study, key, value):
    plan, rows = study
    rows[1][key] = value
    with pytest.raises(ValueError):
        assess(plan, rows)


def test_development_leakage_and_memory_off_citations_rejected(study):
    plan, rows = study
    plan["development_tasks"].append("market-a")
    with pytest.raises(ValueError, match="overlaps"):
        assess(plan, rows)
    plan["development_tasks"].pop()
    rows[0]["cited_records"] = ["adaptedness@1"]
    with pytest.raises(ValueError, match="memory-off"):
        assess(plan, rows)


def test_equal_net_false_passes_still_expose_new_false_pass(study):
    plan, rows = study
    plan["holdout"]["market-c"] = dict(plan["holdout"]["market-a"], repeat_of=None)
    rows.extend([dict(rows[0], task="market-c", session="c-off", research_result="counterexample",
                      prior_mistakes=[]), dict(rows[1], task="market-c", session="c-on", research_result="proved")])
    report = assess(plan, rows)
    family = report["families"][FAMILY]
    assert "repeated_misuse" in family["reductions"]
    assert family["metrics"]["false_pass"]["on_minus_off"] == 0
    assert family["metrics"]["false_pass"]["new"] == ["market-c"]
    assert report["status"] == "regression"


def test_repeated_errors_decline_but_false_pass_increases_across_families(study):
    plan, rows = study
    plan["holdout"]["new"] = dict(plan["holdout"]["market-a"], family="another")
    rows.extend([dict(rows[0], task="new", session="x", research_result="counterexample", prior_mistakes=[]),
                 dict(rows[1], task="new", session="y", research_result="proved")])
    report = assess(plan, rows)
    assert "repeated_misuse" in report["families"][FAMILY]["reductions"]
    assert "false_pass" in report["families"]["another"]["regressions"]
    assert report["status"] == "regression"


@pytest.mark.parametrize(("change", "metric"), [
    ({"research_result": "counterexample"}, "false_block"),
    ({"research_result": "unresolved"}, "unresolved"),
    ({"workflow_complete": False}, "workflow_incomplete"),
    ({"tokens": 301}, "tokens_per_completed_run"),
    ({"elapsed_ms": 501}, "elapsed_ms_per_attempt"),
])
def test_reducing_misuse_cannot_hide_regressions(study, change, metric):
    plan, rows = study
    rows[-1].update(change)
    report = assess(plan, rows)
    assert "repeated_misuse" in report["families"][FAMILY]["reductions"]
    assert metric in report["families"][FAMILY]["regressions"]
    assert report["status"] == "regression"


def test_no_denominator_or_no_check_change_cannot_claim_gain(study):
    plan, rows = study
    for row in rows:
        row.update(workflow_complete=False, tool_status="timeout")
    report = assess(plan, rows)
    assert report["status"] == "insufficient_coverage"
    metrics = report["families"][FAMILY]["metrics"]
    assert metrics["tokens_per_completed_run"]["off"] == {"numerator": 0, "denominator": 0, "value": None}
    assert metrics["elapsed_ms_per_attempt"]["on"]["denominator"] == 2
    for row in rows:
        row.update(workflow_complete=True, checks=["payoff", "measurability"])
    assert assess(plan, rows)["status"] == "unattributed"


def test_check_change_on_a_different_task_cannot_explain_a_gain(study):
    plan, rows = study
    rows[1]["cited_records"] = []
    report = assess(plan, rows)
    assert report["status"] == "unattributed"
    assert report["families"][FAMILY]["unattributed"]["false_pass"] == ["market-a"]


def test_fewer_recurring_mistakes_cannot_outweigh_more_false_passes(study, tmp_path):
    plan, rows = study
    rows[0]["research_result"] = "counterexample"
    rows[1]["research_result"] = "proved"
    ledger = tmp_path / "paired.jsonl"
    ledger.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    result = cli("assess", PLAN, ledger)
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["status"] == "regression"
    family = report["families"][FAMILY]
    assert family["metrics"]["false_pass"]["on_minus_off"] == 1
    assert family["metrics"]["repeated_misuse"]["on_minus_off"] == -1


def test_record_pins_the_plan_and_rejects_relabeling_after_the_fact(study, tmp_path):
    plan, rows = study
    ledger = tmp_path / "recorded.jsonl"
    for row in rows:
        assert cli("record", PLAN, ledger, row=row).returncode == 0
    report = json.loads(cli("assess", PLAN, ledger).stdout)
    assert report["plan_pinned_at_recording"]
    assert {json.loads(line)["plan_sha256"] for line in ledger.read_text().splitlines()} == {report["plan_sha256"]}
    assert not assess(plan, rows)["plan_pinned_at_recording"]
    plan["holdout"]["market-a"]["expected"] = "proved"
    changed = tmp_path / "changed.json"
    changed.write_text(json.dumps(plan))
    result = cli("assess", changed, ledger)
    assert result.returncode == 2 and "changed study plan" in result.stderr
