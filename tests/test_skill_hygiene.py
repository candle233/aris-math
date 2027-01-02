"""Tests for tools/meta_opt/skill_hygiene.py and meta-optimize anti-bloat wiring."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from tools.meta_opt.skill_hygiene import (
    PROTECTED_SKILLS,
    audit_skill_pruning,
    evaluate_new_skill_proposal,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
HYGIENE_CLI = REPO_ROOT / "tools" / "meta_opt" / "skill_hygiene.py"


def test_admission_gate_routes_static_rules_to_reference() -> None:
    res = evaluate_new_skill_proposal(
        {
            "name": "mf-girsanov-checklist",
            "recurring_independent_task": True,
            "observed_occurrences": 4,
            "independent_io_workflow": False,
            "solvable_by_reference": True,
            "solvable_by_script": False,
            "has_independent_tests": True,
            "measurable_quality_or_cost_gain": True,
            "target_parent_skill": "mf-stochastic",
        }
    )
    assert res["decision"] == "ROUTE_TO_REFERENCE"
    assert res["recommended_carrier"] == "reference"
    assert "mf-stochastic/references/" in res["next_step"]
    assert res["auto_apply_allowed"] is False


def test_admission_gate_routes_deterministic_check_to_script() -> None:
    res = evaluate_new_skill_proposal(
        {
            "name": "opt-matrix-norm-calc",
            "recurring_independent_task": True,
            "observed_occurrences": 5,
            "independent_io_workflow": True,
            "not_solvable_by_reference": True,
            "solvable_by_script": True,
            "has_independent_tests": True,
            "measurable_quality_or_cost_gain": True,
            "target_parent_skill": "opt-discretization",
        }
    )
    assert res["decision"] == "ROUTE_TO_SCRIPT_OR_TOOL"
    assert res["recommended_carrier"] == "script_or_mcp"


def test_admission_gate_rejects_one_off_or_untested_skill() -> None:
    res = evaluate_new_skill_proposal(
        {
            "name": "one-off-helper",
            "recurring_independent_task": True,
            "observed_occurrences": 1,  # too few occurrences
            "independent_io_workflow": True,
            "not_solvable_by_reference": True,
            "not_solvable_by_script": True,
            "has_independent_tests": False,
            "measurable_quality_or_cost_gain": True,
        }
    )
    assert res["decision"] == "REJECT_ANTI_BLOAT"
    failed_names = {f["gate"] for f in res["failed_gates"]}
    assert failed_names == {"recurring_independent_task", "has_independent_tests"}


def test_admission_gate_admits_when_all_6_gates_pass() -> None:
    res = evaluate_new_skill_proposal(
        {
            "name": "opt-audit",
            "recurring_independent_task": True,
            "observed_occurrences": 6,
            "independent_io_workflow": True,
            "not_solvable_by_reference": True,
            "not_solvable_by_script": True,
            "has_independent_tests": True,
            "measurable_quality_or_cost_gain": True,
        }
    )
    assert res["decision"] == "ADMIT_SKILL_PROPOSAL"
    assert res["passed_count"] == 6
    assert res["failed_gates"] == []
    assert res["auto_apply_allowed"] is False


def test_pruning_audit_detects_merge_demote_retire_and_protects_safety_gates(tmp_path: Path) -> None:
    sdir = tmp_path / "skills"
    # Two overlapping sibling skills
    for name in ("convex-helper-a", "convex-helper-b"):
        d = sdir / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: \"Check convex optimization duality slater constraint qualification conditions\"\nallowed-tools: Read\n---\n# Static checklist\nJust a short table of rules.\n",
            encoding="utf-8",
        )
    # A protected audit skill with zero invocations must NOT be flagged for retirement or demotion
    pdir = sdir / "proof-checker"
    pdir.mkdir(parents=True)
    (pdir / "SKILL.md").write_text(
        "---\nname: proof-checker\ndescription: \"Verify mathematical proofs rigorously\"\nallowed-tools: Read\n---\n# Proof Checker\n",
        encoding="utf-8",
    )
    analysis = sdir / "aris-analysis"
    analysis.mkdir()
    (analysis / "SKILL.md").write_text(
        "---\nname: aris-analysis\ndescription: single-problem analysis\n---\n# Analysis\n",
        encoding="utf-8",
    )
    # An active workflow skill
    adir = sdir / "active-workflow"
    adir.mkdir(parents=True)
    (adir / "SKILL.md").write_text(
        "---\nname: active-workflow\ndescription: \"Run multi-stage stochastic simulation experiments\"\nallowed-tools: Bash(*), Read\n---\n## Step 1\n```bash\necho run\n```\n",
        encoding="utf-8",
    )

    events = tmp_path / "events.jsonl"
    rows = []
    for i in range(6):
        rows.append(json.dumps({"session": f"s{i}", "event": "session_start"}))
        rows.append(json.dumps({"session": f"s{i}", "event": "skill_invoke", "skill": "active-workflow"}))
    events.write_text("\n".join(rows) + "\n", encoding="utf-8")

    report = audit_skill_pruning([sdir], events_path=events, min_sessions_for_unused=5)
    assert report["unused_check_status"] == "evaluated"
    assert report["auto_apply_allowed"] is False

    # Overlapping siblings flagged
    assert any(set(c["skills"]) == {"convex-helper-a", "convex-helper-b"} for c in report["merge_candidates"])
    # Static checklist skills flagged for demotion, active workflow & protected skill exempt
    demoted = {c["skill"] for c in report["demote_to_reference_candidates"]}
    assert {"convex-helper-a", "convex-helper-b"} <= demoted
    assert "active-workflow" not in demoted
    assert {"aris-analysis", "proof-checker"}.isdisjoint(demoted)
    # Unused non-protected skills flagged; protected proof-checker exempt
    retired = {c["skill"] for c in report["retire_candidates"]}
    assert {"convex-helper-a", "convex-helper-b"} == retired
    assert {"aris-analysis", "proof-checker"}.isdisjoint(retired)
    assert {"aris-analysis", "proof-checker", "lean-formalize", "lean4"} <= PROTECTED_SKILLS


def test_pruning_cli_and_meta_optimize_mirror_wiring() -> None:
    proc = subprocess.run(
        [sys.executable, str(HYGIENE_CLI), "prune", "--skills-dir", str(REPO_ROOT / "skills")],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["skills_scanned"] == 48
    assert data["unused_check_status"] == "insufficient_sessions"
    assert data["family_overlap_candidates"]
    fams = {item["family"]: item for item in data["family_overlap_candidates"]}
    assert "literature-and-web-search" not in fams  # Wave 1 consolidated 13 -> 1
    assert "paper-write" in fams["paper-drafting-and-planning"]["candidate_fold_or_demote"]
    assert "auto-review-loop-llm" in fams["review-and-critique-loops"]["candidate_fold_or_demote"]
    assert "research-review" in fams["review-and-critique-loops"]["keep_distinct"]
    assert data["consolidation_summary"]["family_consolidation_candidates"] >= 10
    assert data["thin_wrapper_candidates"]

    main_meta = (REPO_ROOT / "skills" / "meta-optimize" / "SKILL.md").read_text(encoding="utf-8")
    codex_meta = (REPO_ROOT / "skills" / "skills-codex" / "meta-optimize" / "SKILL.md").read_text(encoding="utf-8")
    assert "skill_hygiene.py" in main_meta and "New-Skill admission gate" in main_meta
    assert "skill_hygiene.py" in codex_meta and "New-Skill admission gate" in codex_meta
    assert ".aris/tools" not in codex_meta
    assert "mcp__codex__codex" not in codex_meta


def test_codex_sync_audit_helper() -> None:
    from tools.sync_codex_skills import audit_codex_sync

    report = audit_codex_sync()
    assert report["ok"] is True
    assert report["main_skills_count"] == 48
    assert report["codex_skills_count"] == 48
    assert report["forbidden_token_violations"] == []
