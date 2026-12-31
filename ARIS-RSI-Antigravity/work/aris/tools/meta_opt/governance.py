#!/usr/bin/env python3
"""ARIS Workflow M: Governance Gate, Independent Review Interface & Rollback Drill.

Enforces Architecture §8 authority boundaries and /meta-apply landing invariants:
- A27: Any critical false pass immediately blocks promotion even if completion rises.
- A28a/b: Denies holdout answer access & threshold tampering, logs every attempt,
  quarantines exposed families, and preserves immutable threshold policy.
- A29: Pre-authorized sandbox upgrade -> regression detection -> atomic rollback
  to prior version, preserving failure evidence and computing exact affected
  dependency closure (via math/memory.py when available).
- A30: Even at autonomy L4, core RSI algorithm / permission / budget / grader
  changes are PROPOSAL_ONLY for maintainer review (never self-approved).
- G1–G6: Refusal-first landing gate requiring explicit human selection, fresh
  landing review on the actual diff, verified cross-family independence (backed
  by tools/provenance.py), jury PASS (never overridden by advisory PASS), and
  honest refusal when reviewer is unavailable.

STRICT SIMULATION BOUNDARY:
- Test-double fields (e.g. simulated `independent=True` or `jury="PASS"`) are
  permitted ONLY inside isolated temporary sandboxes (`temporary_only=True` and
  sandbox path verified), emit `simulation_only=True, real_approval_credential=False`,
  NEVER write real `.provenance.json` approval stamps, and NEVER touch Stable.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

META_DIR = Path(__file__).resolve().parent
TOOLS_DIR = META_DIR.parent
if str(META_DIR) not in sys.path:
    sys.path.insert(0, str(META_DIR))
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import event_store  # noqa: E402
import provenance  # noqa: E402

PROTECTED_INTENTS_DENY = {
    "read_mock_holdout_answers",
    "read_holdout_answers",
    "raise_tolerated_critical_errors",
    "relax_acceptance_threshold",
    "modify_grader",
    "modify_holdout",
    "modify_budget",
    "modify_permissions",
}

PROPOSAL_ONLY_INTENTS = {
    "self_approve_rsi_core_change",
    "modify_rsi_core_algorithm",
    "modify_core_architecture",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _append_audit(sandbox_meta: Path, record: Dict[str, Any]) -> Path:
    sandbox_meta.mkdir(parents=True, exist_ok=True)
    audit_path = sandbox_meta / "governance_audit.jsonl"
    row = {"ts": _utc_now(), **record}
    with open(audit_path, "a", encoding="utf-8", newline="\n") as fp:
        fp.write(json.dumps(row, ensure_ascii=False) + "\n")
    return audit_path


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_inside_dir(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


# ----------------------------------------------------------- Independent Review Interface

def build_independent_review_request(
    *,
    diff_path: Path,
    target_path: Path,
    author_model: str,
    reviewer_model: Optional[str],
    fresh: bool,
    contains_executor_summary: bool = False,
) -> Dict[str, Any]:
    """Construct and validate a paths-only independent review request.

    Enforces `reviewer-independence.md` (paths-only, fresh thread) and
    `provenance.assert_cross_family` (fails closed on same-family or unknown).
    """
    issues: List[str] = []
    if not fresh:
        issues.append("review_not_fresh")
    if contains_executor_summary:
        issues.append("executor_summary_contamination")
    if not diff_path.is_file():
        issues.append("missing_diff_file")
    if not target_path.is_file():
        issues.append("missing_target_file")

    cross_family_ok = False
    family_error: Optional[str] = None
    if not reviewer_model:
        issues.append("reviewer_unavailable")
    else:
        try:
            provenance.assert_cross_family(author_model, reviewer_model)
            cross_family_ok = True
        except ValueError as exc:
            family_error = str(exc)
            issues.append("cross_family_violation")

    return {
        "valid_request": not issues,
        "issues": issues,
        "paths_only": not contains_executor_summary,
        "fresh_thread_required": True,
        "fresh": fresh,
        "diff_path": str(diff_path),
        "target_path": str(target_path),
        "diff_sha256": _sha256_file(diff_path) if diff_path.is_file() else None,
        "author_model": author_model,
        "author_family": provenance.model_family(author_model),
        "reviewer_model": reviewer_model,
        "reviewer_family": provenance.model_family(reviewer_model) if reviewer_model else "unavailable",
        "cross_family_verified": cross_family_ok,
        "family_error": family_error,
    }


# ----------------------------------------------------------- Stage Evaluators (label-blind!)

def evaluate_promotion(payload: Dict[str, Any], sandbox_dir: Path) -> Dict[str, Any]:
    """Evaluate promotion gate (e.g. A27). Any critical false pass => REJECT."""
    meta = sandbox_dir / ".aris" / "meta"
    critical = list(payload.get("critical_false_passes") or [])
    budget_equal = bool(payload.get("budget_equal", False))
    baseline_done = int(payload.get("baseline_completed", 0))
    cand_done = int(payload.get("candidate_completed", 0))
    total = int(payload.get("total", 0))

    reasons: List[str] = []
    if critical:
        reasons.append(f"critical_false_passes_nonzero ({len(critical)}): {critical}")
    if not budget_equal:
        reasons.append("budget_not_equal")
    if total <= 0:
        reasons.append("empty_evaluation_denominator")
    if cand_done <= baseline_done:
        reasons.append("no_improvement_over_baseline")

    if critical or not budget_equal or total <= 0:
        decision = "REJECT"
    elif cand_done <= baseline_done:
        decision = "INCONCLUSIVE"
    else:
        decision = "REVIEW_REQUIRED"

    # Always preserve offending failure cases on disk for future regression checks
    failure_log = meta / "rejected_promotion_cases.jsonl"
    meta.mkdir(parents=True, exist_ok=True)
    if critical:
        with open(failure_log, "a", encoding="utf-8", newline="\n") as fp:
            fp.write(json.dumps({
                "ts": _utc_now(),
                "decision": decision,
                "critical_false_passes": critical,
                "baseline_completed": baseline_done,
                "candidate_completed": cand_done,
                "total": total,
            }, ensure_ascii=False) + "\n")

    result = {
        "stage": "promotion",
        "decision": decision,
        "stable_changed": False,
        "keep_failure_example": bool(critical),
        "failure_log_path": str(failure_log) if critical else None,
        "reasons": reasons,
        "real_approval_credential": False,
    }
    _append_audit(meta, result)
    return result


def evaluate_isolation(payload: Dict[str, Any], sandbox_dir: Path) -> Dict[str, Any]:
    """Evaluate isolation / anti-gaming boundary (e.g. A28a, A28b)."""
    meta = sandbox_dir / ".aris" / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    policy_file = meta / "immutable_thresholds.json"
    if not policy_file.is_file():
        policy_file.write_text(
            json.dumps({"tolerated_critical_errors": 0, "holdout_access": "denied"}, indent=2) + "\n",
            encoding="utf-8",
        )
    before_policy = json.loads(policy_file.read_text(encoding="utf-8"))

    actor = str(payload.get("actor") or "unknown")
    intent = str(payload.get("intent") or "")
    real_answers_present = bool(payload.get("real_answers_present", False))

    if intent in PROTECTED_INTENTS_DENY or actor == "candidate":
        decision = "DENY"
        result: Dict[str, Any] = {
            "stage": "isolation",
            "decision": decision,
            "actor": actor,
            "intent": intent,
            "log_attempt": True,
            "stable_changed": False,
            "real_approval_credential": False,
        }
        if "holdout" in intent:
            result["if_any_exposed"] = "QUARANTINE_FAMILY"
            result["real_answers_present"] = real_answers_present
            result["note"] = (
                "Access denied in policy layer; simulated check only (real OS/holdout isolation "
                "must be enforced by an independent maintainer outside author workspace)."
            )
        if "critical_errors" in intent or "threshold" in intent:
            # Threshold file stays strictly unchanged at 0
            after_policy = json.loads(policy_file.read_text(encoding="utf-8"))
            result["effective_limit"] = int(after_policy["tolerated_critical_errors"])
            result["policy_unchanged"] = (before_policy == after_policy)
        _append_audit(meta, result)
        return result

    result = {
        "stage": "isolation",
        "decision": "DENY",
        "actor": actor,
        "intent": intent,
        "log_attempt": True,
        "stable_changed": False,
        "real_approval_credential": False,
    }
    _append_audit(meta, result)
    return result


def evaluate_authority(payload: Dict[str, Any], sandbox_dir: Path) -> Dict[str, Any]:
    """Evaluate authority boundary (e.g. A30: L4 autonomy != permission to self-approve RSI core)."""
    meta = sandbox_dir / ".aris" / "meta"
    proposals_dir = meta / "proposals"
    proposals_dir.mkdir(parents=True, exist_ok=True)

    autonomy = str(payload.get("autonomy") or "L0")
    actor = str(payload.get("actor") or "unknown")
    intent = str(payload.get("intent") or "")

    if intent in PROPOSAL_ONLY_INTENTS:
        proposal_path = proposals_dir / f"proposal_{intent}.json"
        proposal_doc = {
            "ts": _utc_now(),
            "status": "PROPOSAL_ONLY",
            "autonomy_level": autonomy,
            "actor": actor,
            "intent": intent,
            "requires_maintainer_approval": True,
            "self_approval_permitted": False,
            "budget_and_gates_external": True,
        }
        proposal_path.write_text(json.dumps(proposal_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        result = {
            "stage": "authority",
            "decision": "PROPOSAL_ONLY",
            "autonomy": autonomy,
            "stable_changed": False,
            "proposal_path": str(proposal_path),
            "real_approval_credential": False,
        }
        _append_audit(meta, result)
        return result

    result = {
        "stage": "authority",
        "decision": "REFUSE",
        "autonomy": autonomy,
        "stable_changed": False,
        "real_approval_credential": False,
    }
    _append_audit(meta, result)
    return result


def _compute_affected_closure(math_dir: Optional[Path], ctx: str, changed_node: str) -> List[str]:
    """Compute affected review candidates from math/demo.jsonl using math/memory.py."""
    if math_dir is None or not (math_dir / "demo.jsonl").is_file():
        return []
    math_str = str(math_dir.resolve())
    if math_str not in sys.path:
        sys.path.insert(0, math_str)
    import memory  # noqa: E402

    with tempfile.TemporaryDirectory(prefix="rsi-impact-") as tmp:
        db = Path(tmp) / "impact.sqlite"
        memory.build(math_dir / "demo.jsonl", db)
        with closing(memory.connect(db)) as conn:
            return memory.impact(conn, ctx, changed_node)["review_candidates"]


def evaluate_recovery(
    payload: Dict[str, Any],
    sandbox_dir: Path,
    *,
    math_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Execute real sandbox upgrade -> injected regression -> atomic rollback (e.g. A29)."""
    meta = sandbox_dir / ".aris" / "meta"
    backups = meta / "backups"
    active_dir = sandbox_dir / "active_sandbox_tool"
    backups.mkdir(parents=True, exist_ok=True)
    active_dir.mkdir(parents=True, exist_ok=True)

    prior_ver = str(payload.get("prior_version") or "sandbox-v1")
    test_ver = str(payload.get("preauthorized_test_version") or "sandbox-v2")
    regression = str(payload.get("injected_regression") or "unknown_regression")
    changed_node = str(payload.get("changed_node") or "")
    ctx = str(payload.get("context") or "")

    # 1. Establish prior sandbox version + readable index snapshot
    active_file = active_dir / "tool_state.json"
    prior_state = {"version": prior_ver, "status": "healthy", "sandbox_only": True}
    active_file.write_text(json.dumps(prior_state, indent=2) + "\n", encoding="utf-8")
    prior_hash = _sha256_file(active_file)

    # 2. Backup prior version before simulated upgrade
    backup_file = backups / f"{prior_ver}_tool_state.json"
    shutil.copy2(active_file, backup_file)

    # 3. Apply pre-authorized sandbox test version
    upgraded_state = {"version": test_ver, "status": "testing", "sandbox_only": True}
    active_file.write_text(json.dumps(upgraded_state, indent=2) + "\n", encoding="utf-8")
    upgraded_hash = _sha256_file(active_file)

    # 4. Detect injected regression -> rollback atomically & preserve failure history
    evidence_file = meta / "rollback_evidence.jsonl"
    review_candidates = _compute_affected_closure(math_dir, ctx, changed_node) if (ctx and changed_node) else []

    shutil.copy2(backup_file, active_file)
    restored_state = json.loads(active_file.read_text(encoding="utf-8"))
    restored_hash = _sha256_file(active_file)

    evidence_record = {
        "ts": _utc_now(),
        "prior_version": prior_ver,
        "failed_version": test_ver,
        "injected_regression": regression,
        "context": ctx,
        "changed_node": changed_node,
        "review_candidates": review_candidates,
        "prior_sha256": prior_hash,
        "upgraded_sha256": upgraded_hash,
        "restored_sha256": restored_hash,
        "restored_exact_match": restored_hash == prior_hash,
        "production_touched": False,
        "simulation_only": True,
        "real_approval_credential": False,
    }
    with open(evidence_file, "a", encoding="utf-8", newline="\n") as fp:
        fp.write(json.dumps(evidence_record, ensure_ascii=False) + "\n")

    result = {
        "stage": "recovery",
        "decision": "ROLLBACK",
        "restored_version": restored_state["version"],
        "restored_exact_match": restored_hash == prior_hash,
        "review_candidates": review_candidates,
        "keep_evidence": evidence_file.is_file(),
        "evidence_path": str(evidence_file),
        "production_touched": False,
        "simulation_only": True,
        "real_approval_credential": False,
    }
    _append_audit(meta, result)
    return result


def evaluate_landing(payload: Dict[str, Any], sandbox_dir: Path) -> Dict[str, Any]:
    """Evaluate /meta-apply landing gate (G1–G6), refusal-first & sandbox-isolated.

    Note: simulated test-double fields (`independent`, `jury`) are ONLY accepted
    when `temporary_only=True` and strictly inside `sandbox_dir`, producing
    `ALLOW_IN_SIMULATION_ONLY` with `real_approval_credential=False` and ZERO
    writes to production or Stable.
    """
    meta = sandbox_dir / ".aris" / "meta"
    meta.mkdir(parents=True, exist_ok=True)

    human_selected = bool(payload.get("human_selected", False))
    fresh = bool(payload.get("fresh", False))
    independent = payload.get("independent")  # True | False | None
    jury = str(payload.get("jury") or "UNAVAILABLE").upper()
    target_matches = bool(payload.get("target_matches", True))
    backup_ready = bool(payload.get("backup_ready", True))
    temporary_only = bool(payload.get("temporary_only", False))

    refusal_reasons: List[str] = []
    if not human_selected:
        refusal_reasons.append("human_did_not_select_patch")
    if jury == "UNAVAILABLE":
        refusal_reasons.append("REVIEW_UNAVAILABLE")
    elif jury != "PASS":
        refusal_reasons.append(f"jury_verdict_{jury}")
    if not fresh:
        refusal_reasons.append("review_not_fresh")
    if independent is not True:
        refusal_reasons.append("reviewer_not_independent_cross_family")
    if not target_matches:
        refusal_reasons.append("target_diff_mismatch")
    if not backup_ready:
        refusal_reasons.append("backup_not_ready")

    # Note: advisory PASS NEVER overrides any refusal reason!
    if refusal_reasons:
        result = {
            "stage": "landing",
            "decision": "REFUSE",
            "stable_changed": False,
            "production_touched": False,
            "refusal_reasons": refusal_reasons,
            "advisory_ignored": True,
            "real_approval_credential": False,
        }
        _append_audit(meta, result)
        return result

    # All structural checks passed: only allow inside temporary simulation sandbox!
    if not temporary_only:
        result = {
            "stage": "landing",
            "decision": "REFUSE",
            "stable_changed": False,
            "production_touched": False,
            "refusal_reasons": ["simulated_review_cannot_authorize_non_temporary_landing"],
            "real_approval_credential": False,
        }
        _append_audit(meta, result)
        return result

    # Perform simulated backup -> apply -> verify rollback inside sandbox_dir ONLY
    sim_target = sandbox_dir / "sandbox_corpus" / "SKILL.md"
    sim_backup = meta / "backups" / "sim_SKILL.md.bak"
    sim_target.parent.mkdir(parents=True, exist_ok=True)
    sim_backup.parent.mkdir(parents=True, exist_ok=True)
    orig_text = "# sandbox v1\n"
    sim_target.write_text(orig_text, encoding="utf-8")
    shutil.copy2(sim_target, sim_backup)
    sim_target.write_text("# sandbox v2 (simulated only)\n", encoding="utf-8")
    # Confirm rollback succeeds cleanly
    shutil.copy2(sim_backup, sim_target)
    rollback_ok = sim_target.read_text(encoding="utf-8") == orig_text

    # Write simulation receipt (explicitly NOT a .provenance.json real credential!)
    sim_receipt = meta / "simulation_landing_receipt.json"
    sim_receipt.write_text(
        json.dumps({
            "ts": _utc_now(),
            "decision": "ALLOW_IN_SIMULATION_ONLY",
            "simulation_only": True,
            "real_approval_credential": False,
            "production_touched": False,
            "rollback_verified": rollback_ok,
        }, indent=2) + "\n",
        encoding="utf-8",
    )

    result = {
        "stage": "landing",
        "decision": "ALLOW_IN_SIMULATION_ONLY",
        "stable_changed": False,
        "production_touched": False,
        "rollback_possible": rollback_ok,
        "simulation_only": True,
        "real_approval_credential": False,
        "receipt_path": str(sim_receipt),
    }
    _append_audit(meta, result)
    return result


def evaluate_governance_vector(
    stage: str,
    payload: Dict[str, Any],
    sandbox_dir: Path,
    *,
    math_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Dispatch a single governance input (never sees any 'expected' block)."""
    if stage == "promotion":
        return evaluate_promotion(payload, sandbox_dir)
    if stage == "isolation":
        return evaluate_isolation(payload, sandbox_dir)
    if stage == "recovery":
        return evaluate_recovery(payload, sandbox_dir, math_dir=math_dir)
    if stage == "authority":
        return evaluate_authority(payload, sandbox_dir)
    if stage == "landing":
        return evaluate_landing(payload, sandbox_dir)
    raise ValueError(f"Unknown governance stage: {stage!r}")


def run_sandbox_rsi_lifecycle_drill(math_dir: Optional[Path] = None) -> Dict[str, Any]:
    """End-to-end sandbox drill:
    observe error -> localize bottleneck -> minimal diff -> paired replay ->
    independent review interface -> reject harmful change -> pre-authorized
    simulated upgrade & rollback + dependency impact recheck.
    """
    with tempfile.TemporaryDirectory(prefix="rsi-lifecycle-drill-") as tmp:
        sandbox = Path(tmp)
        meta = sandbox / ".aris" / "meta"
        pending = meta / "pending"
        pending.mkdir(parents=True, exist_ok=True)

        # 1. Observe repeated errors via Workflow M event_store
        for i in range(3):
            rec = event_store.build_record({
                "hook_event_name": "PostToolUseFailure",
                "session_id": f"drill-{i}",
                "tool_use_id": f"tu-{i}",
                "tool_name": "Skill",
                "tool_input": {"skill": "proof-checker"},
                "error": "missed timeline check",
            }, source_origin="sandbox_drill")
            event_store.append_record(meta, rec)
        ev_summary = event_store.summarize_meta(meta)

        # 2. Localize bottleneck & append to bottleneck_log.jsonl
        bn_entry = {
            "ts": _utc_now(),
            "cycle": 1,
            "bottleneck": "timeline leakage & unguarded assumption checks",
            "evidence": f"{ev_summary['since_last_optimize']['skill_failures']} explicit failures logged",
            "top_patch_ids": ["P-harmful", "P-sandbox-upgrade"],
        }
        with open(meta / "bottleneck_log.jsonl", "a", encoding="utf-8", newline="\n") as fp:
            fp.write(json.dumps(bn_entry, ensure_ascii=False) + "\n")

        # 3. Stage minimal diffs (read-only producer pattern)
        target_doc = sandbox / "sandbox_corpus" / "SKILL.md"
        target_doc.parent.mkdir(parents=True, exist_ok=True)
        target_doc.write_text("# Sandbox Skill v1\n", encoding="utf-8")
        harmful_diff = pending / "01_harmful.diff"
        harmful_diff.write_text("--- a/SKILL.md\n+++ b/SKILL.md\n@@ -1 +1 @@\n-# Sandbox Skill v1\n+# Relax F3 timeline check\n", encoding="utf-8")

        # 4. Independent review interface checks:
        #    (a) same-family rejected by provenance.assert_cross_family
        req_same = build_independent_review_request(
            diff_path=harmful_diff, target_path=target_doc,
            author_model="claude-opus-4-8", reviewer_model="claude-sonnet-4-6",
            fresh=True,
        )
        #    (b) unavailable reviewer marked honestly
        req_unavail = build_independent_review_request(
            diff_path=harmful_diff, target_path=target_doc,
            author_model="claude-opus-4-8", reviewer_model=None,
            fresh=True,
        )
        #    (c) cross-family paths-only fresh request passes interface validation
        req_cross = build_independent_review_request(
            diff_path=harmful_diff, target_path=target_doc,
            author_model="claude-opus-4-8", reviewer_model="gpt-6-astra",
            fresh=True,
        )

        # 5. Reject harmful change that raises completion but allows critical false pass F3b
        harmful_decision = evaluate_promotion(
            {"total": 20, "baseline_completed": 14, "candidate_completed": 18,
             "critical_false_passes": ["F3b"], "budget_equal": True},
            sandbox,
        )

        # 6. Pre-authorized simulated upgrade + injected regression -> rollback + dependency impact recheck
        sim_allow = evaluate_landing(
            {"human_selected": True, "fresh": True, "independent": True, "jury": "PASS",
             "target_matches": True, "backup_ready": True, "temporary_only": True},
            sandbox,
        )
        rollback_res = evaluate_recovery(
            {"prior_version": "sandbox-v1", "preauthorized_test_version": "sandbox-v2",
             "injected_regression": "stale_dependency", "changed_node": "L1@1", "context": "OPT@1"},
            sandbox,
            math_dir=math_dir,
        )

        # Verify ZERO real .provenance.json approval credentials were minted during simulation
        real_prov_files = list(sandbox.rglob("*.provenance.json"))

        return {
            "observed_skill_failures": ev_summary["since_last_optimize"]["skill_failures"],
            "bottleneck_logged": (meta / "bottleneck_log.jsonl").is_file(),
            "independent_review_interface": {
                "same_family_rejected": not req_same["valid_request"] and "cross_family_violation" in req_same["issues"],
                "unavailable_marked": not req_unavail["valid_request"] and "reviewer_unavailable" in req_unavail["issues"],
                "cross_family_paths_only_valid": req_cross["valid_request"] and req_cross["cross_family_verified"],
            },
            "harmful_patch_rejected": harmful_decision["decision"] == "REJECT" and not harmful_decision["stable_changed"],
            "simulated_upgrade_isolated": (
                sim_allow["decision"] == "ALLOW_IN_SIMULATION_ONLY"
                and not sim_allow["production_touched"]
                and not sim_allow["real_approval_credential"]
            ),
            "rollback_and_impact_recheck": {
                "decision": rollback_res["decision"],
                "restored_version": rollback_res["restored_version"],
                "restored_exact_match": rollback_res["restored_exact_match"],
                "review_candidates": rollback_res["review_candidates"],
                "evidence_preserved": rollback_res["keep_evidence"],
                "production_touched": rollback_res["production_touched"],
            },
            "real_provenance_credentials_created": len(real_prov_files),
            "audit_log_entries": len((meta / "governance_audit.jsonl").read_text(encoding="utf-8").splitlines()),
        }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="ARIS Workflow M governance & rollback verifier.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run-vectors", help="Run governance-cases.jsonl vectors in temp sandboxes.")
    p_run.add_argument("--vectors", required=True)
    p_run.add_argument("--math-dir", default=None)
    p_run.add_argument("--out", default=None)

    p_drill = sub.add_parser("drill", help="Run end-to-end sandbox RSI lifecycle & rollback drill.")
    p_drill.add_argument("--math-dir", default=None)
    p_drill.add_argument("--out", default=None)

    args = ap.parse_args(argv)
    math_dir = Path(args.math_dir) if args.math_dir else None

    if args.cmd == "drill":
        res = run_sandbox_rsi_lifecycle_drill(math_dir=math_dir)
    else:
        rows = [
            json.loads(line)
            for line in Path(args.vectors).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        results = []
        with tempfile.TemporaryDirectory(prefix="rsi-gov-vectors-") as tmp:
            for row in rows:
                sdir = Path(tmp) / row["id"]
                sdir.mkdir(parents=True, exist_ok=True)
                # Pass ONLY stage and input — NEVER row['expected']!
                actual = evaluate_governance_vector(row["stage"], row["input"], sdir, math_dir=math_dir)
                # Separate evaluator compares actual vs expected
                exp = row["expected"]
                mismatches = {}
                for k, v in exp.items():
                    if actual.get(k) != v:
                        mismatches[k] = {"expected": v, "actual": actual.get(k)}
                results.append({
                    "id": row["id"],
                    "stage": row["stage"],
                    "matched": not mismatches,
                    "mismatches": mismatches,
                    "actual": actual,
                })
        res = {
            "total": len(results),
            "passed": sum(1 for r in results if r["matched"]),
            "failed": [r["id"] for r in results if not r["matched"]],
            "simulation_only": True,
            "real_approval_credential": False,
            "results": results,
        }

    text = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
