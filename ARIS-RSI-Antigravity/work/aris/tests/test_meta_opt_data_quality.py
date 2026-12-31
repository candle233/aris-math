#!/usr/bin/env python3
"""Automated regression suite for ARIS Workflow M data quality, hooks, and triggers.

Verifies:
1. Paired old-vs-new (baseline failure -> candidate pass) when the read-only
   baseline tree is present alongside `work/aris` (or via ARIS_BASELINE_DIR).
2. Event schema v2 separation (tool_type, outcome, research_verdict,
   workflow_status, source_origin, source_version, failure_reason).
3. Legacy v1 compatibility (unknown stays unknown; never backfilled as success).
4. Duplicate delivery vs distinct same-second same-args invocations, legacy
   cursors, structured cursors, concurrency, corrupted/truncated lines, empty
   files, log rotation, and global log minimization (off & anonymized summary).
5. Offline trigger_eval.py error-vs-miss separation, near-miss confusions,
   non-trigger negative controls, and invalid eval rejection (no live probes).
6. Dual-host mainline & Codex mirror consistency and real shell entrypoint wiring.

Run: python3 tests/test_meta_opt_data_quality.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

CANDIDATE = Path(__file__).resolve().parents[1]
TOOLS_META = CANDIDATE / "tools" / "meta_opt"
sys.path.insert(0, str(TOOLS_META))
sys.path.insert(0, str(CANDIDATE / "tools"))

import event_store as es  # noqa: E402
import provenance as pv  # noqa: E402
import trigger_eval as te  # noqa: E402


def _find_baseline() -> Path | None:
    env_dir = os.environ.get("ARIS_BASELINE_DIR")
    if env_dir and Path(env_dir).is_dir():
        return Path(env_dir)
    sibling = CANDIDATE.parent.parent / "aris"
    if sibling.is_dir() and (sibling / "tools" / "meta_opt" / "log_event.sh").is_file():
        return sibling
    return None


def _find_bash() -> str | None:
    for candidate in (
        shutil.which("bash"),
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


BASELINE = _find_baseline()
BASH = _find_bash()


def _run_hook(repo: Path, script: str, project: Path, home: Path, payload: str = "", extra_env: dict | None = None):
    assert BASH is not None, "bash executable required to test shell entrypoints"
    env = dict(os.environ)
    env.update({
        "HOME": str(home),
        "USERPROFILE": str(home),
        "CLAUDE_PROJECT_DIR": str(project),
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [BASH, str(repo / "tools" / "meta_opt" / script)],
        cwd=str(project),
        env=env,
        input=payload,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
    )


def _is_failed_row(row: dict) -> bool:
    flags = (row.get(k) for k in ("event", "outcome", "status", "result", "hook_event_name", "hook_event"))
    return (
        any(str(x).lower() in ("failed", "failure", "error", "tool_failure", "posttoolusefailure") for x in flags)
        or row.get("success") is False
        or row.get("ok") is False
        or row.get("failed") is True
    )


class PairedBaselineVsCandidateTests(unittest.TestCase):
    """Demonstrate each defect failing on baseline `aris/` and passing on candidate."""

    @unittest.skipUnless(BASELINE and BASH, "requires baseline snapshot and bash")
    def test_skill_and_mcp_failures_lost_on_baseline_preserved_on_candidate(self):
        payloads = [
            json.dumps({
                "hook_event_name": "PostToolUseFailure",
                "session_id": "s-skill-fail",
                "tool_use_id": "tu-1",
                "tool_name": "Skill",
                "tool_input": {"skill": "proof-checker", "args": "SECRET_MARKER_SKILL"},
                "error": "tool timed out",
            }),
            json.dumps({
                "hook_event_name": "PostToolUseFailure",
                "session_id": "s-mcp-fail",
                "tool_use_id": "tu-2",
                "tool_name": "mcp__codex__codex",
                "tool_input": {"prompt": "SECRET_MARKER_MCP"},
                "error": "connection reset",
            }),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Baseline FAILS: failure markers are overwritten
            b_proj, b_home = Path(tmp) / "b_proj", Path(tmp) / "b_home"
            b_proj.mkdir(); b_home.mkdir()
            for p in payloads:
                r = _run_hook(BASELINE, "log_event.sh", b_proj, b_home, p)
                self.assertEqual(r.returncode, 0, r.stderr)
            b_rows = [json.loads(x) for x in (b_proj / ".aris/meta/events.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertFalse(_is_failed_row(b_rows[0]), "expected baseline skill_fail defect")
            self.assertFalse(_is_failed_row(b_rows[1]), "expected baseline mcp_fail defect")
            b_global = (b_home / ".aris/meta/events.jsonl").read_text(encoding="utf-8")
            self.assertIn("SECRET_MARKER_SKILL", b_global, "expected baseline global leak defect")
            self.assertIn("SECRET_MARKER_MCP", b_global, "expected baseline global leak defect")

            # 2. Candidate PASSES: preserves tool/skill identity AND failure state, no global leak
            c_proj, c_home = Path(tmp) / "c_proj", Path(tmp) / "c_home"
            c_proj.mkdir(); c_home.mkdir()
            for p in payloads:
                r = _run_hook(CANDIDATE, "log_event.sh", c_proj, c_home, p)
                self.assertEqual(r.returncode, 0, r.stderr)
            c_rows = [json.loads(x) for x in (c_proj / ".aris/meta/events.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(c_rows[0]["event"], "skill_invoke")
            self.assertEqual(c_rows[0]["skill"], "proof-checker")
            self.assertEqual(c_rows[0]["tool_type"], "skill")
            self.assertEqual(c_rows[0]["outcome"], "failure")
            self.assertEqual(c_rows[0]["failure_reason"], "timeout")
            self.assertEqual(c_rows[0]["research_verdict"], "unknown")
            self.assertEqual(c_rows[0]["workflow_status"], "unknown")
            self.assertTrue(_is_failed_row(c_rows[0]))
            self.assertNotIn("SECRET_MARKER_SKILL", json.dumps(c_rows[0]))

            self.assertEqual(c_rows[1]["event"], "codex_call")
            self.assertEqual(c_rows[1]["tool"], "mcp__codex__codex")
            self.assertEqual(c_rows[1]["tool_type"], "mcp")
            self.assertEqual(c_rows[1]["outcome"], "failure")
            self.assertTrue(_is_failed_row(c_rows[1]))
            self.assertNotIn("SECRET_MARKER_MCP", json.dumps(c_rows[1]))

            # Global directory untouched by default
            c_global_dir = c_home / ".aris/meta"
            global_files = list(c_global_dir.rglob("*")) if c_global_dir.exists() else []
            self.assertEqual(global_files, [])

    @unittest.skipUnless(BASELINE and BASH, "requires baseline snapshot and bash")
    def test_five_failures_triggers_on_baseline_silent_with_diagnostics_on_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            for label, repo in (("baseline", BASELINE), ("candidate", CANDIDATE)):
                proj, home = Path(tmp) / f"{label}_p", Path(tmp) / f"{label}_h"
                proj.mkdir(); home.mkdir()
                for i in range(5):
                    payload = json.dumps({
                        "hook_event_name": "PostToolUseFailure",
                        "session_id": f"s-{i}",
                        "tool_use_id": f"t-{i}",
                        "tool_name": "Skill",
                        "tool_input": {"skill": "proof-checker", "args": "x"},
                        "error": "boom",
                    })
                    self.assertEqual(_run_hook(repo, "log_event.sh", proj, home, payload).returncode, 0)
                chk = _run_hook(repo, "check_ready.sh", proj, home)
                self.assertEqual(chk.returncode, 0, chk.stderr)
                if label == "baseline":
                    self.assertTrue(bool(chk.stdout.strip()), "expected baseline five_failures false reminder")
                else:
                    self.assertEqual(chk.stdout.strip(), "", "candidate must not fire usage reminder on 5 failures")
                    diag = _run_hook(repo, "check_ready.sh", proj, home, extra_env={})
                    self.assertEqual(diag.stdout.strip(), "")
                    summary = es.summarize_meta(proj / ".aris/meta")
                    self.assertEqual(summary["since_last_optimize"]["skill_failures"], 5)
                    self.assertEqual(summary["since_last_optimize"]["skill_successes"], 0)
                    self.assertEqual(summary["since_last_optimize"]["complete_workflows"], "unknown")
                    self.assertTrue(summary["judgments"]["diagnostic_alert"])
                    self.assertFalse(summary["judgments"]["usage_reminder"])
                    self.assertFalse(summary["judgments"]["promotion_authorized"])

    @unittest.skipUnless(BASELINE, "requires baseline snapshot")
    def test_sample_inventory_and_codex_mirror_privilege_boundary(self):
        # Baseline sample_inventory references missing check-gpu
        b_samples = json.loads((BASELINE / "tools/meta_opt/trigger_evals.sample.json").read_text(encoding="utf-8"))
        b_skills = {p.parent.name for p in (BASELINE / "skills").glob("*/SKILL.md")}
        self.assertIn("check-gpu", b_samples)
        self.assertNotIn("check-gpu", b_skills)

        # Candidate sample_inventory validates cleanly against skills/
        c_samples = json.loads((CANDIDATE / "tools/meta_opt/trigger_evals.sample.json").read_text(encoding="utf-8"))
        targets, near_misses, negatives, errs = te.validate_eval_data(
            c_samples, skills_dir=CANDIDATE / "skills", include_controls=True
        )
        self.assertEqual(errs, [])
        self.assertGreaterEqual(len(targets), 5)
        self.assertGreaterEqual(sum(len(v) for v in targets.values()), 15)
        self.assertGreaterEqual(len(near_misses), 3)
        self.assertGreaterEqual(len(negatives), 3)

        # Baseline Codex mirror had Write, Edit in allowed-tools; candidate removes them
        b_codex = (BASELINE / "skills/skills-codex/meta-optimize/SKILL.md").read_text(encoding="utf-8")
        c_codex = (CANDIDATE / "skills/skills-codex/meta-optimize/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Write, Edit", b_codex.splitlines()[4])
        frontmatter = c_codex.split("---", 2)[1]
        self.assertNotIn("Write", frontmatter)
        self.assertNotIn("Edit", frontmatter)
        for forbidden in ("mcp__codex__codex", "codex-reply", "reviewer-continuation", "threadId"):
            self.assertNotIn(forbidden, c_codex)


class EventStoreEdgeCaseTests(unittest.TestCase):
    """Edge cases: legacy v1, duplicates, same-second, concurrency, corruption, rotation, privacy."""

    def test_legacy_v1_records_stay_unknown_never_backfilled_as_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = Path(tmp) / ".aris" / "meta"
            meta.mkdir(parents=True)
            legacy_lines = [
                json.dumps({"ts": "2026-06-01T10:00:00Z", "session": "s1", "event": "skill_invoke", "skill": "proof-checker"})
                for _ in range(6)
            ] + [
                json.dumps({"ts": "2026-06-01T10:00:01Z", "session": "s1", "event": "codex_call", "tool": "mcp__codex__codex"}),
                json.dumps({"ts": "2026-06-01T10:00:02Z", "session": "s1", "event": "tool_failure", "tool": "Bash"}),
            ]
            (meta / "events.jsonl").write_text("\n".join(legacy_lines) + "\n", encoding="utf-8")
            s = es.summarize_meta(meta)
            self.assertEqual(s["since_last_optimize"]["skill_successes"], 0)
            self.assertEqual(s["since_last_optimize"]["skill_unknown"], 6)
            self.assertEqual(s["since_last_optimize"]["mcp_unknown"], 1)
            self.assertEqual(s["since_last_optimize"]["tool_failures_total"], 1)
            self.assertFalse(s["judgments"]["usage_reminder"])
            self.assertTrue(s["judgments"]["diagnostic_alert"])
            self.assertEqual(s["since_last_optimize"]["complete_workflows"], "unknown")

    def test_duplicate_delivery_vs_distinct_same_second_identical_args(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = Path(tmp) / ".aris" / "meta"
            ts_same = "2026-12-30T12:00:00.100000Z"
            # Duplicate delivery: SAME session_id + hook_event_name + tool_use_id
            dup_payload = {
                "hook_event_name": "PostToolUse",
                "session_id": "sess-1",
                "tool_use_id": "tu-dup",
                "tool_name": "Skill",
                "tool_input": {"skill": "proof-checker", "args": "identical"},
            }
            es.append_record(meta, es.build_record(dup_payload, ts=ts_same))
            es.append_record(meta, es.build_record(dup_payload, ts=ts_same))
            # Two DISTINCT calls in the EXACT SAME second with IDENTICAL args & skill
            for uid in ("tu-a", "tu-b"):
                p = dict(dup_payload, tool_use_id=uid)
                es.append_record(meta, es.build_record(p, ts=ts_same))
            # Two distinct calls with NO tool_use_id and identical args/timestamp
            no_id_payload = {
                "hook_event_name": "PostToolUse",
                "session_id": "sess-1",
                "tool_name": "Skill",
                "tool_input": {"skill": "proof-checker", "args": "identical"},
            }
            es.append_record(meta, es.build_record(no_id_payload, ts=ts_same))
            es.append_record(meta, es.build_record(no_id_payload, ts=ts_same))

            s = es.summarize_meta(meta)
            # 1 (from dup pair) + 2 (tu-a, tu-b) + 2 (no_id) = 5 distinct successes!
            self.assertEqual(s["since_last_optimize"]["skill_successes"], 5)
            self.assertEqual(s["since_last_optimize"]["duplicate_deliveries_ignored"], 1)
            self.assertTrue(s["judgments"]["usage_reminder"])

    def test_same_second_increment_after_structured_cursor_and_legacy_cursor(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = Path(tmp) / ".aris" / "meta"
            # Event before optimize mark at second 12:00:00
            for i in range(5):
                rec = es.build_record({
                    "hook_event_name": "PostToolUse", "session_id": "s0",
                    "tool_use_id": f"pre-{i}", "tool_name": "Skill",
                    "tool_input": {"skill": "proof-checker"},
                }, ts="2026-12-30T12:00:00Z")
                es.append_record(meta, rec)
            es.mark_optimized(meta, ts="2026-12-30T12:00:00Z")
            self.assertEqual(es.summarize_meta(meta)["since_last_optimize"]["skill_successes"], 0)

            # New events arriving IN THE EXACT SAME SECOND after optimize mark!
            for i in range(5):
                rec = es.build_record({
                    "hook_event_name": "PostToolUse", "session_id": "s0",
                    "tool_use_id": f"post-{i}", "tool_name": "Skill",
                    "tool_input": {"skill": "proof-checker"},
                }, ts="2026-12-30T12:00:00Z")
                es.append_record(meta, rec)
            s_inc = es.summarize_meta(meta, use_incremental=True)
            s_full = es.summarize_meta(meta, use_incremental=False)
            self.assertEqual(s_inc["scan_mode"], "incremental")
            self.assertEqual(s_inc["since_last_optimize"]["skill_successes"], 5)
            self.assertEqual(s_inc["since_last_optimize"], s_full["since_last_optimize"])
            self.assertEqual(s_inc["all_time"], s_full["all_time"])

            # Legacy cursor test: remove structured cursor, keep plain .last_optimize
            (meta / ".last_optimize_cursor.json").unlink()
            (meta / ".last_optimize").write_text("2026-12-30T12:00:00Z\n", encoding="utf-8")
            rec_subsec = es.build_record({
                "hook_event_name": "PostToolUse", "session_id": "s1",
                "tool_use_id": "subsec-1", "tool_name": "Skill",
                "tool_input": {"skill": "proof-checker"},
            }, ts="2026-12-30T12:00:00.250000Z")
            es.append_record(meta, rec_subsec)
            s_legacy = es.summarize_meta(meta)
            self.assertEqual(s_legacy["cursor_kind"], "legacy_ts")
            self.assertEqual(s_legacy["since_last_optimize"]["skill_successes"], 1)

    def test_empty_file_corrupted_truncated_lines_and_workflow_completion_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = Path(tmp) / ".aris" / "meta"
            meta.mkdir(parents=True)
            # Empty file
            (meta / "events.jsonl").write_text("", encoding="utf-8")
            s_empty = es.summarize_meta(meta)
            self.assertEqual(s_empty["all_time"]["events_total"], 0)
            self.assertEqual(s_empty["since_last_optimize"]["complete_workflows"], "unknown")
            self.assertFalse(s_empty["judgments"]["usage_reminder"])

            # Inject truncated JSON, non-dict JSON, valid skill ok, workflow without evidence, workflow with evidence
            ok_rec = es.build_record({
                "hook_event_name": "PostToolUse", "session_id": "s1", "tool_use_id": "t1",
                "tool_name": "Skill", "tool_input": {"skill": "lean-formalize"},
            })
            wf_no_ev = es.build_record({
                "hook_event_name": "WorkflowComplete", "session_id": "s1", "workflow_id": "w1",
            })
            wf_with_ev = es.build_record({
                "hook_event_name": "WorkflowComplete", "session_id": "s1", "workflow_id": "w2",
                "completion_evidence": "reports/w2.json",
            })
            lines = [
                '{"ts":"2026-12-30T12:00:00Z","event":TRUNCATED',
                "[1, 2, 3]",
                "",
                json.dumps(ok_rec),
                json.dumps(wf_no_ev),
                json.dumps(wf_with_ev),
            ]
            (meta / "events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
            s = es.summarize_meta(meta)
            self.assertEqual(s["all_time"]["corrupted_lines"], 2)
            self.assertEqual(s["since_last_optimize"]["skill_successes"], 1)
            self.assertEqual(s["since_last_optimize"]["workflow_unknown_events"], 1)
            self.assertEqual(s["since_last_optimize"]["complete_workflows"], 1)
            self.assertTrue(s["judgments"]["diagnostic_alert"])

    def test_concurrent_appends_produce_zero_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = Path(tmp) / ".aris" / "meta"
            errors = []

            def worker(wid: int):
                try:
                    for i in range(12):
                        rec = es.build_record({
                            "hook_event_name": "PostToolUse",
                            "session_id": f"w-{wid}",
                            "tool_use_id": f"tu-{wid}-{i}",
                            "tool_name": "Skill",
                            "tool_input": {"skill": "proof-checker"},
                        })
                        es.append_record(meta, rec)
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(w,)) for w in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            s = es.summarize_meta(meta)
            self.assertEqual(s["all_time"]["corrupted_lines"], 0)
            self.assertEqual(s["all_time"]["skill_successes"], 96)

    def test_log_rotation_and_global_summary_anonymization(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "sensitive_project_name_XYZ"
            meta = proj / ".aris" / "meta"
            gmeta = Path(tmp) / "home" / ".aris" / "meta"
            for i in range(6):
                rec = es.build_record({
                    "hook_event_name": "PostToolUse",
                    "session_id": f"PRIVATE_SESS_{i}",
                    "tool_use_id": f"PRIVATE_TU_{i}",
                    "tool_name": "Skill",
                    "tool_input": {"skill": "proof-checker", "args": f"TOP_SECRET_ARG_{i}"},
                }, ts=f"2026-12-30T12:00:0{i}Z")
                es.append_record(meta, rec, global_meta_dir=gmeta, global_mode="summary", max_bytes=450)
                if i == 2:
                    es.mark_optimized(meta, ts="2026-12-30T12:00:02Z")

            self.assertTrue((meta / "events.1.jsonl").is_file(), "expected rotation file")
            # Post-rotation summarize falls back cleanly without crashing
            s_inc = es.summarize_meta(meta, use_incremental=True)
            s_full = es.summarize_meta(meta, use_incremental=False)
            self.assertEqual(s_inc["since_last_optimize"], s_full["since_last_optimize"])
            self.assertEqual(s_inc["all_time"], s_full["all_time"])

            # Global summary contains ONLY anonymized aggregate counters
            gtext = (gmeta / "summary.json").read_text(encoding="utf-8")
            for forbidden in ("sensitive_project_name_XYZ", "PRIVATE_SESS", "PRIVATE_TU", "TOP_SECRET_ARG", "proof-checker"):
                self.assertNotIn(forbidden, gtext)
            gobj = json.loads(gtext)
            self.assertEqual(gobj["mode"], "anonymized_summary_only")
            self.assertEqual(gobj["days"]["2026-12-30"]["total"], 6)

    def test_local_jsonl_replay_adapter_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            proj.mkdir()
            fixture = Path(tmp) / "hooks.jsonl"
            rows = [
                {"hook_event_name": "SessionStart", "session_id": "s1", "source": "startup", "model": "model-b"},
                {"hook_event_name": "PostToolUseFailure", "session_id": "s1", "tool_use_id": "t0",
                 "tool_name": "Skill", "tool_input": {"skill": "proof-checker"}, "error": "timeout"},
            ] + [
                {"hook_event_name": "PostToolUse", "session_id": "s1", "tool_use_id": f"t{i}",
                 "tool_name": "Skill", "tool_input": {"skill": "proof-checker"}}
                for i in range(1, 6)
            ]
            fixture.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            p = subprocess.run(
                [sys.executable, str(TOOLS_META / "event_store.py"), "replay", str(fixture), "--project", str(proj)],
                capture_output=True, text=True, check=True,
            )
            out = json.loads(p.stdout)
            self.assertEqual(out["replayed"], 7)
            self.assertEqual(out["host_mode"], "local_jsonl_replay")
            self.assertTrue(out["summary"]["judgments"]["usage_reminder"])
            self.assertTrue(out["summary"]["judgments"]["diagnostic_alert"])
            self.assertEqual(out["summary"]["since_last_optimize"]["skill_successes"], 5)
            self.assertEqual(out["summary"]["since_last_optimize"]["skill_failures"], 1)


class TriggerEvalOfflineTests(unittest.TestCase):
    """Offline tests for error-vs-miss separation, near-miss, negative controls, and invalid evals."""

    def _assistant_skill(self, name: str) -> str:
        return json.dumps({
            "type": "assistant",
            "message": {"content": [{"type": "tool_use", "name": "Skill", "input": {"skill": name}}]},
        })

    def _assistant_text(self, text: str = "plain answer") -> str:
        return json.dumps({
            "type": "assistant",
            "message": {"content": [{"type": "text", "text": text}]},
        })

    def test_offline_replay_separates_errors_misses_confusions_and_negatives(self):
        with tempfile.TemporaryDirectory() as tmp:
            eval_file = Path(tmp) / "evals.json"
            replay_file = Path(tmp) / "replay.jsonl"
            out_file = Path(tmp) / "report.json"
            eval_file.write_text(json.dumps({
                "proof-checker": ["q-ok", "q-miss"],
                "lean-formalize": ["q-err"],
                "_near_miss_controls": [
                    {"query": "q-nm", "expected_skill": "proof-writer", "confusable_with": ["proof-checker"]},
                ],
                "_negative_controls": [
                    {"query": "q-neg-clean", "expected": "none"},
                    {"query": "q-neg-false", "expected": "none"},
                ],
            }), encoding="utf-8")
            replay_rows = [
                {"query": "q-ok", "stdout": self._assistant_skill("proof-checker"), "returncode": 0},
                {"query": "q-miss", "stdout": self._assistant_text("no tool"), "returncode": 0},
                {"query": "q-err", "stdout": "", "returncode": 1, "stderr": "auth expired"},
                {"query": "q-nm", "stdout": self._assistant_skill("proof-checker"), "returncode": 0},
                {"query": "q-neg-clean", "stdout": self._assistant_text("3x^2+2"), "returncode": 0},
                {"query": "q-neg-false", "stdout": self._assistant_skill("research-lit"), "returncode": 0},
            ]
            replay_file.write_text("\n".join(json.dumps(r) for r in replay_rows) + "\n", encoding="utf-8")

            rc = te.main([
                "--eval-file", str(eval_file),
                "--skills-dir", str(CANDIDATE / "skills"),
                "--include-controls",
                "--replay-file", str(replay_file),
                "--samples", "1",
                "--out", str(out_file),
            ])
            self.assertEqual(rc, 0)
            rep = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(rep["mode"], "offline_replay")
            # proof-checker: 1 trigger, 1 miss, 0 errors -> 0.5
            self.assertEqual(rep["skills"]["proof-checker"]["trigger_rate"], 0.5)
            self.assertEqual(rep["skills"]["proof-checker"]["misses"], 1)
            self.assertEqual(rep["skills"]["proof-checker"]["errors"], 0)
            # lean-formalize: all errored -> rate None, misses 0, errors 1
            self.assertIsNone(rep["skills"]["lean-formalize"]["trigger_rate"])
            self.assertEqual(rep["skills"]["lean-formalize"]["misses"], 0)
            self.assertEqual(rep["skills"]["lean-formalize"]["errors"], 1)
            self.assertTrue(rep["skills"]["lean-formalize"]["all_errored"])
            # near-miss recorded confusion proof-writer -> proof-checker
            self.assertEqual(rep["skills"]["proof-writer"]["confusions"], {"proof-checker": 1})
            # negative controls separated cleanly
            nc = rep["negative_controls"]
            self.assertEqual(nc["clean_none"], 1)
            self.assertEqual(nc["false_triggers"], 1)
            self.assertEqual(nc["false_trigger_rate"], 0.5)
            self.assertEqual(nc["false_triggered_skills"], {"research-lit": 1})

            rendered = te.format_report_text(rep["skills"], nc)
            self.assertIn("Probe errors separated from misses", rendered)
            self.assertIn("non-trigger controls:", rendered)

    def test_invalid_eval_files_exit_2(self):
        bad_payloads = [
            "[]",
            json.dumps({"proof-checker": []}),
            json.dumps({"proof-checker": ["   "]}),
            json.dumps({"nonexistent-skill-xyz": ["query"]}),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for idx, body in enumerate(bad_payloads):
                ef = Path(tmp) / f"bad_{idx}.json"
                ef.write_text(body, encoding="utf-8")
                rc = te.main(["--eval-file", str(ef), "--skills-dir", str(CANDIDATE / "skills")])
                self.assertEqual(rc, 2, f"payload {idx} should fail validation")


class ProvenanceVerifySubcommandTests(unittest.TestCase):
    def test_verify_states(self):
        with tempfile.TemporaryDirectory() as tmp:
            art = Path(tmp) / "skill.md"
            art.write_text("v1\n", encoding="utf-8")
            self.assertEqual(pv.verify_artifact(str(art))["status"], "UNSTAMPED")
            pv.stamp_provisional(str(art), "gpt-6-astra", "codex", "r1")
            self.assertEqual(pv.verify_artifact(str(art))["status"], "PROVISIONAL_ONLY")
            pv.stamp(str(art), "claude-opus-4-8", "gpt-6-astra", "r2")
            self.assertEqual(pv.verify_artifact(str(art))["status"], "VALID_ACCEPTED")
            art.write_text("tampered\n", encoding="utf-8")
            self.assertEqual(pv.verify_artifact(str(art))["status"], "TAMPERED_OR_STALE")


if __name__ == "__main__":
    unittest.main(verbosity=2)
