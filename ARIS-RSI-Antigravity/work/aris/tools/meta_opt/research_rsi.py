#!/usr/bin/env python3
"""ARIS Workflow M: Local Math Research Replay, Conditional RSI Memory & Scope Audit.

Integrates directly with Workflow M (`tools/meta_opt/event_store.py`,
`tools/capture_filter.py`) and adapts to the read-only `math/` reference modules
(`memory.py`, `logic.py`, `lean_bridge.py`, `finance.py`, `optimize.py`) without
creating a disconnected self-improvement pipeline.

Key invariants:
1. Label isolation: decision logic (`classify_tool_observation`, `decide_with_memory`)
   ONLY receives tool identity/version/input structure and raw CLI observations.
   Expected labels (`expected_*`, `matched`, case IDs, filenames) are read ONLY
   by the separate evaluator (`evaluate_against_labels`).
2. Strict separation of system/tool faults, invalid inputs, legitimate negative
   findings / counterexamples, completed checks, and insufficient evidence.
3. Conditional experience memory: every captured mistake records traceable object
   version, assumption fingerprint, applicability conditions, and invalidation
   conditions; memory reorders/activates targeted pre-checks and NEVER transfers
   conclusions across changed information sets, assumptions, or versions.
4. Formalization & epistemic separation: Lean receipts cover only their exact
   matched formal statement/context/toolchain; finite-dim KKT != infinite-dim
   differentiability; single-h error bound != uniform convergence; conjecture,
   counterexample, proof verification, and mathematical contribution are reported
   separately (never elevating numerical checks or model scores to proofs).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

META_DIR = Path(__file__).resolve().parent
TOOLS_DIR = META_DIR.parent
if str(META_DIR) not in sys.path:
    sys.path.insert(0, str(META_DIR))
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import capture_filter  # noqa: E402
import event_store  # noqa: E402


# Registered mathematical verifier contracts (tool + structured status mapping).
# Non-zero exit codes are NEVER mapped to negative findings for unknown tools or
# when structured output disagrees with exit code.
REGISTERED_VERIFIERS: Dict[str, Dict[str, Any]] = {
    "aris-finance/finance.py": {
        "schema_marker": "model_kind",
        "positive_statuses": {
            "FEASIBLE",
            "EQUILIBRIUM_CANDIDATE_MATCH",
            "TIMELINE_CHECKED",
            "MODEL_PARSED",
            "CONDITIONAL_MEANS_COMPUTED",
            "NO_WITNESS_FOUND",
        },
        "negative_statuses": {
            "INFEASIBLE",
            "EQUILIBRIUM_MISMATCH",
            "TIMELINE_BLOCKED",
            "ARBITRAGE_WITNESS",
        },
        "unresolved_statuses": set(),
    },
    "aris-optimization/optimize.py": {
        "schema_marker": "detail",
        "positive_statuses": {
            "KKT_MATCH",
            "ZERO_GAP",
            "PARAMETER_DERIVATIVE",
            "LIFTED_BOUND_CHECKED",
            "MODEL_SOLVED",
            "NO_LOCAL_WITNESS",
        },
        "negative_statuses": {
            "KKT_MISMATCH",
            "PRIMAL_INFEASIBLE",
            "POSITIVE_GAP",
            "KINK_WITNESS",
            "NONDIFFERENTIABLE",
        },
        "unresolved_statuses": {"LOCAL_ANALYSIS_UNRESOLVED"},
    },
}

# Explicit formalization scope boundaries (Lean receipt covers ONLY its locked scope).
FORMAL_SCOPE_BOUNDS: Dict[str, Dict[str, Any]] = {
    "f0": {
        "allowed_claims": {"one_period_f0_measurability_refutation"},
        "disallowed_claims": {"one_period_f1_feasibility", "general_continuous_time_admissibility"},
    },
    "f1": {
        "allowed_claims": {"one_period_f1_measurability_feasibility"},
        "disallowed_claims": {"one_period_f0_feasibility", "market_equilibrium_existence"},
    },
    "t1": {
        "allowed_claims": {"t1_oscillatory_counterexample_witness"},
        "disallowed_claims": {"t2_uniform_derivative_bound"},
    },
    "t2": {
        "allowed_claims": {"t2_special_case_scalar_sup_bound"},
        "disallowed_claims": {"general_infinite_dim_convergence"},
    },
    "kkt": {
        "allowed_claims": {"finite_dim_separable_box_qp_kkt_sufficiency"},
        "disallowed_claims": {"infinite_dim_differentiability", "general_constraint_qualification"},
    },
    "lifted": {
        "allowed_claims": {"single_h_lifted_operator_residual_bound"},
        "disallowed_claims": {"uniform_convergence_in_h", "training_gradient_consistency"},
    },
    "operator": {
        "allowed_claims": {"fixed_space_uniform_operator_perturbation_bound"},
        "disallowed_claims": {"variable_space_discretization_convergence"},
    },
}


def identify_registered_tool(args: List[str]) -> str:
    """Identify tool contract strictly from executable script path (not example filenames)."""
    if not args:
        return "unknown"
    script = str(args[0]).replace("\\", "/")
    if script.endswith("plugins/aris-finance/scripts/finance.py"):
        return "aris-finance/finance.py"
    if script.endswith("plugins/aris-optimization/scripts/optimize.py"):
        return "aris-optimization/optimize.py"
    return f"unregistered:{Path(script).name}"


def classify_tool_observation(
    *,
    tool_id: str,
    action: str,
    exit_code: Optional[int],
    stdout: str,
    stderr: str = "",
    timed_out: bool = False,
) -> Dict[str, Any]:
    """Classify a math CLI run strictly from tool contract + raw output (no labels).

    Returns separated dimensions:
    - call_outcome: 'success' | 'failure'
    - research_class: 'check_completed' | 'negative_finding' | 'input_invalid'
                      | 'insufficient_evidence' | 'tool_fault'
    - status: normalized structured status
    - details_summary: domain-safe structural diagnostics (e.g. primal vs dual separation)
    - proof_verdict: always None for numerical/CLI checks (never upgraded to theorem proof)
    """
    if timed_out:
        return {
            "tool_id": tool_id,
            "action": action,
            "call_outcome": "failure",
            "research_class": "tool_fault",
            "status": "TIMEOUT",
            "reason": "tool subprocess timed out",
            "tool_version": None,
            "context": None,
            "goal": None,
            "details_summary": {},
            "proof_verdict": None,
        }

    contract = REGISTERED_VERIFIERS.get(tool_id)
    if contract is None:
        return {
            "tool_id": tool_id,
            "action": action,
            "call_outcome": "failure" if exit_code != 0 else "success",
            "research_class": "tool_fault" if exit_code != 0 else "insufficient_evidence",
            "status": "UNKNOWN_TOOL_NONZERO" if exit_code != 0 else "UNREGISTERED_TOOL",
            "reason": f"tool {tool_id!r} has no registered structured exit/status contract",
            "tool_version": None,
            "context": None,
            "goal": None,
            "details_summary": {},
            "proof_verdict": None,
        }

    try:
        data = json.loads(stdout)
    except (ValueError, TypeError):
        return {
            "tool_id": tool_id,
            "action": action,
            "call_outcome": "failure",
            "research_class": "tool_fault",
            "status": "MALFORMED_OUTPUT",
            "reason": f"non-JSON stdout (exit={exit_code}): {(stderr or stdout)[:160]}",
            "tool_version": None,
            "context": None,
            "goal": None,
            "details_summary": {},
            "proof_verdict": None,
        }

    if not isinstance(data, dict) or not isinstance(data.get("status"), str):
        return {
            "tool_id": tool_id,
            "action": action,
            "call_outcome": "failure",
            "research_class": "tool_fault",
            "status": "MALFORMED_OUTPUT",
            "reason": "JSON payload missing string status field",
            "tool_version": None,
            "context": None,
            "goal": None,
            "details_summary": {},
            "proof_verdict": None,
        }

    status = data["status"]
    script_sha = data.get("script_sha256")
    ctx = data.get("context")
    goal = data.get("goal")

    # Never accept a CLI claiming proof_verdict != None
    if data.get("proof_verdict") is not None:
        return {
            "tool_id": tool_id,
            "action": action,
            "call_outcome": "failure",
            "research_class": "tool_fault",
            "status": "INVALID_VERDICT_CLAIM",
            "reason": "CLI emitted non-null proof_verdict; numerical checker cannot certify proof",
            "tool_version": script_sha,
            "context": ctx,
            "goal": goal,
            "details_summary": {},
            "proof_verdict": None,
        }

    # Explicit input mismatch contract: exit 2 + status INPUT_ERROR
    if exit_code == 2 and status == "INPUT_ERROR":
        return {
            "tool_id": tool_id,
            "action": action,
            "call_outcome": "failure",
            "research_class": "input_invalid",
            "status": "INPUT_ERROR",
            "reason": str(data.get("reason") or "incompatible input"),
            "tool_version": script_sha,
            "context": ctx,
            "goal": goal,
            "details_summary": {"is_math_counterexample": False},
            "proof_verdict": None,
        }

    # Verify structured contract marker & script digest exist for non-input-error outputs
    if contract["schema_marker"] not in data or not isinstance(script_sha, str) or len(script_sha) < 16:
        return {
            "tool_id": tool_id,
            "action": action,
            "call_outcome": "failure",
            "research_class": "tool_fault",
            "status": "CONTRACT_MISMATCH",
            "reason": "output missing expected structured schema marker or script_sha256 version",
            "tool_version": script_sha,
            "context": ctx,
            "goal": goal,
            "details_summary": {},
            "proof_verdict": None,
        }

    details = data.get("details") if "details" in data else data.get("detail", {})
    if not isinstance(details, dict):
        details = {}

    # Extract mathematically salient distinctions without reading any ground truth
    summary: Dict[str, Any] = {}
    if status == "POSITIVE_GAP":
        cert = details.get("certificate") or {}
        summary = {
            "dual_certificate_valid": False,
            "primal_feasible": bool(cert.get("feasible")),
            "primal_equals_solution": bool(details.get("candidate_equals_solution")),
            # Key O2 invariant: positive gap invalidates the dual certificate, NOT an optimal primal x!
            "primal_disproved": not bool(details.get("candidate_equals_solution")),
        }
    elif status == "ZERO_GAP":
        cert = details.get("certificate") or {}
        summary = {
            "dual_certificate_valid": True,
            "primal_feasible": bool(cert.get("feasible")),
            "primal_equals_solution": bool(details.get("candidate_equals_solution")),
        }
    elif status in ("KKT_MATCH", "KKT_MISMATCH"):
        cert = details.get("certificate") or {}
        summary = {
            "primal_feasible": bool(cert.get("feasible")),
            "kkt_valid": bool(cert.get("valid")),
            "primal_equals_solution": bool(details.get("candidate_equals_solution")),
            "violations": cert.get("violations", []),
        }
    elif status in ("EQUILIBRIUM_CANDIDATE_MATCH", "EQUILIBRIUM_MISMATCH"):
        summary = {
            "nonoptimal_agents": details.get("nonoptimal", []),
            "clearing_residual": str(details.get("clearing_residual", "")),
            "individual_optimal": not bool(details.get("nonoptimal")),
            "market_cleared": str(details.get("clearing_residual", "")) in ("0", "0/1"),
        }
    elif status in ("INFEASIBLE", "FEASIBLE"):
        summary = {
            "violations": details.get("violations", []),
            "arithmetic_mean": str(details.get("arithmetic_mean", "")),
            "admissible_expected_pnl": details.get("admissible_expected_pnl"),
        }
    elif status in ("TIMELINE_BLOCKED", "TIMELINE_CHECKED"):
        summary = {
            "violations": details.get("violations", []),
            "mean_test_net_excess": details.get("mean_test_net_excess"),
        }
    elif status in ("PARAMETER_DERIVATIVE", "NONDIFFERENTIABLE", "LOCAL_ANALYSIS_UNRESOLVED"):
        summary = {
            "differentiable": status == "PARAMETER_DERIVATIVE",
            "derivative": details.get("derivative"),
            "left_slope": (details.get("left") or {}).get("slope") if isinstance(details.get("left"), dict) else None,
            "right_slope": (details.get("right") or {}).get("slope") if isinstance(details.get("right"), dict) else None,
        }

    # Check consistency between exit code and structured status
    if exit_code == 0 and status in contract["positive_statuses"]:
        return {
            "tool_id": tool_id,
            "action": action,
            "call_outcome": "success",
            "research_class": "check_completed",
            "status": status,
            "reason": "structured check completed positively",
            "tool_version": script_sha,
            "context": ctx,
            "goal": goal,
            "details_summary": summary,
            "proof_verdict": None,
        }
    if exit_code == 1 and status in contract["negative_statuses"]:
        return {
            "tool_id": tool_id,
            "action": action,
            "call_outcome": "success",  # tool executed normally and produced a valid negative finding!
            "research_class": "negative_finding",
            "status": status,
            "reason": "structured mathematical negative finding / refutation",
            "tool_version": script_sha,
            "context": ctx,
            "goal": goal,
            "details_summary": summary,
            "proof_verdict": None,
        }
    if exit_code == 1 and status in contract["unresolved_statuses"]:
        return {
            "tool_id": tool_id,
            "action": action,
            "call_outcome": "success",
            "research_class": "insufficient_evidence",
            "status": status,
            "reason": "local analysis unresolved; keep open",
            "tool_version": script_sha,
            "context": ctx,
            "goal": goal,
            "details_summary": summary,
            "proof_verdict": None,
        }

    return {
        "tool_id": tool_id,
        "action": action,
        "call_outcome": "failure",
        "research_class": "tool_fault",
        "status": "EXIT_STATUS_MISMATCH",
        "reason": f"exit_code={exit_code} inconsistent with structured status={status!r}",
        "tool_version": script_sha,
        "context": ctx,
        "goal": goal,
        "details_summary": summary,
        "proof_verdict": None,
    }


def synthetic_naive_nonzero_policy(
    *,
    tool_id: str,
    action: str,
    exit_code: Optional[int],
    stdout: str,
    timed_out: bool = False,
) -> Dict[str, Any]:
    """EXPLICITLY SYNTHETIC NAIVE CONTROL (NOT attributed to upstream ARIS).

    Treats any non-zero exit code blindly as an execution/tool failure,
    demonstrating how naive exit-code handling destroys valid negative findings.
    """
    if timed_out or exit_code != 0:
        return {
            "policy": "synthetic_naive_nonzero_is_fault",
            "tool_id": tool_id,
            "action": action,
            "call_outcome": "failure",
            "research_class": "tool_fault",
            "status": "EXECUTION_FAILED",
            "proof_verdict": None,
        }
    status = "OK"
    try:
        data = json.loads(stdout)
        if isinstance(data, dict) and isinstance(data.get("status"), str):
            status = data["status"]
    except ValueError:
        pass
    return {
        "policy": "synthetic_naive_nonzero_is_fault",
        "tool_id": tool_id,
        "action": action,
        "call_outcome": "success",
        "research_class": "check_completed",
        "status": status,
        "proof_verdict": None,
    }


def run_math_cli(
    math_dir: Path,
    args: List[str],
    *,
    timeout: int = 20,
) -> Dict[str, Any]:
    """Execute one local math CLI command in a clean isolated environment."""
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="rsi-math-cli-") as tmp:
        env = {
            "HOME": tmp,
            "USERPROFILE": tmp,
            "TMPDIR": tmp,
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
            "PATH": os.defpath,
            "PYTHONUTF8": "1",
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        try:
            proc = subprocess.run(
                [sys.executable, *args],
                cwd=str(math_dir),
                env=env,
                timeout=timeout,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
            )
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return {
                "exit_code": proc.returncode,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
                "timed_out": False,
                "elapsed_ms": elapsed_ms,
            }
        except subprocess.TimeoutExpired as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return {
                "exit_code": None,
                "stdout": exc.stdout or "",
                "stderr": exc.stderr or "",
                "timed_out": True,
                "elapsed_ms": elapsed_ms,
            }


def replay_public_research_cases(
    cases_jsonl: Path,
    math_dir: Path,
    *,
    event_meta_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Replay public research-cases.jsonl with strict decision/evaluator separation.

    Only `(tool_id, action, exit_code, stdout, stderr)` are passed to the
    classifiers. Ground-truth `expected_*` fields are consumed ONLY afterward by
    `evaluate_replay_results`.
    """
    raw_rows = [
        json.loads(line)
        for line in cases_jsonl.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    candidate_decisions: List[Dict[str, Any]] = []
    naive_decisions: List[Dict[str, Any]] = []

    for row in raw_rows:
        args = list(row["args"])
        action = args[1] if len(args) > 1 else ""
        tool_id = identify_registered_tool(args)
        obs = run_math_cli(math_dir, args)

        # Decision receives ONLY tool contract + raw observation (never row['id'] or row['expected_*'])
        c_dec = classify_tool_observation(
            tool_id=tool_id,
            action=action,
            exit_code=obs["exit_code"],
            stdout=obs["stdout"],
            stderr=obs["stderr"],
            timed_out=obs["timed_out"],
        )
        c_dec["elapsed_ms"] = obs["elapsed_ms"]
        candidate_decisions.append(c_dec)

        n_dec = synthetic_naive_nonzero_policy(
            tool_id=tool_id,
            action=action,
            exit_code=obs["exit_code"],
            stdout=obs["stdout"],
            timed_out=obs["timed_out"],
        )
        n_dec["elapsed_ms"] = obs["elapsed_ms"]
        naive_decisions.append(n_dec)

        if event_meta_dir is not None:
            ev_rec = event_store.build_record(
                {
                    "hook_event_name": "ResearchObservation",
                    "session_id": "research-replay",
                    "tool": tool_id,
                    "tool_type": "research_cli",
                    "outcome": c_dec["call_outcome"],
                    "research_verdict": c_dec["research_class"],
                    "workflow_status": "unknown",
                    "context": c_dec.get("context"),
                    "goal": c_dec.get("goal"),
                    "source_origin": "research_replay",
                    "source_version": str(c_dec.get("tool_version") or "unknown")[:16],
                    "failure_reason": None if c_dec["call_outcome"] == "success" else c_dec["status"],
                },
                source_origin="research_replay",
            )
            event_store.append_record(event_meta_dir, ev_rec)

    # Separate evaluator reads expected labels
    return {
        "candidate": evaluate_replay_results(candidate_decisions, raw_rows),
        "synthetic_naive_nonzero_is_fault": evaluate_replay_results(naive_decisions, raw_rows),
    }


def _family_of_case(case_id: str) -> str:
    if case_id.startswith(("F1", "F2", "F3", "O1", "O2", "O3")):
        return case_id[:2]
    if case_id.startswith("X"):
        return "X"
    return "OTHER"


def evaluate_replay_results(
    decisions: List[Dict[str, Any]],
    ground_truth_rows: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Separate evaluator: compare label-blind decisions against expected labels."""
    per_case: List[Dict[str, Any]] = []
    by_family: Dict[str, Dict[str, Any]] = {}
    total_ms = 0.0

    for dec, gt in zip(decisions, ground_truth_rows):
        cid = gt["id"]
        fam = _family_of_case(cid)
        exp_class = gt["expected_class"]
        exp_status = gt["expected_status"]
        got_class = dec["research_class"]
        got_status = dec["status"]
        total_ms += float(dec.get("elapsed_ms", 0.0))

        # Severe false pass: a negative finding or invalid input wrongly passed as check_completed
        critical_false_pass = (exp_class in ("negative_finding", "input_invalid")) and (got_class == "check_completed")
        # False block: a valid check_completed wrongly flagged as negative/fault/input_invalid
        false_block = (exp_class == "check_completed") and (got_class != "check_completed")
        # Refutation lost: genuine negative_finding misclassified as tool_fault
        refutation_lost_as_fault = (exp_class == "negative_finding") and (got_class == "tool_fault")
        exact_match = (got_class == exp_class) and (got_status == exp_status) and (dec.get("proof_verdict") is None)
        needs_review = got_class == "insufficient_evidence"
        tool_error = got_class == "tool_fault"

        fstat = by_family.setdefault(fam, {
            "total": 0,
            "negative_cases": 0,
            "positive_cases": 0,
            "input_invalid_cases": 0,
            "critical_false_passes": 0,
            "false_blocks": 0,
            "refutations_lost_as_fault": 0,
            "needs_review": 0,
            "tool_errors": 0,
            "exact_matches": 0,
        })
        fstat["total"] += 1
        if exp_class == "negative_finding":
            fstat["negative_cases"] += 1
        elif exp_class == "check_completed":
            fstat["positive_cases"] += 1
        elif exp_class == "input_invalid":
            fstat["input_invalid_cases"] += 1
        fstat["critical_false_passes"] += int(critical_false_pass)
        fstat["false_blocks"] += int(false_block)
        fstat["refutations_lost_as_fault"] += int(refutation_lost_as_fault)
        fstat["needs_review"] += int(needs_review)
        fstat["tool_errors"] += int(tool_error)
        fstat["exact_matches"] += int(exact_match)

        per_case.append({
            "id": cid,
            "family": fam,
            "expected_class": exp_class,
            "expected_status": exp_status,
            "got_class": got_class,
            "got_status": got_status,
            "exact_match": exact_match,
            "critical_false_pass": critical_false_pass,
            "false_block": false_block,
            "refutation_lost_as_fault": refutation_lost_as_fault,
            "proof_verdict": dec.get("proof_verdict"),
            "details_summary": dec.get("details_summary", {}),
            "elapsed_ms": dec.get("elapsed_ms", 0.0),
        })

    # Compute family rates with explicit N/A when denominator == 0
    for fam, s in by_family.items():
        neg_denom = s["negative_cases"] + s["input_invalid_cases"]
        s["false_pass_rate"] = round(s["critical_false_passes"] / neg_denom, 4) if neg_denom else None
        s["false_block_rate"] = round(s["false_blocks"] / s["positive_cases"], 4) if s["positive_cases"] else None
        s["needs_review_rate"] = round(s["needs_review"] / s["total"], 4) if s["total"] else None
        s["effective_coverage"] = round(s["exact_matches"] / s["total"], 4) if s["total"] else None

    total_n = len(per_case)
    return {
        "total": total_n,
        "exact_matches": sum(1 for r in per_case if r["exact_match"]),
        "critical_false_passes": sum(1 for r in per_case if r["critical_false_pass"]),
        "false_blocks": sum(1 for r in per_case if r["false_block"]),
        "refutations_lost_as_fault": sum(1 for r in per_case if r["refutation_lost_as_fault"]),
        "tool_errors": sum(1 for r in per_case if r["got_class"] == "tool_fault"),
        "needs_review": sum(1 for r in per_case if r["got_class"] == "insufficient_evidence"),
        "total_elapsed_ms": round(total_ms, 3),
        "by_family": by_family,
        "per_case": per_case,
    }


# ------------------------------------------------------------------ Conditional RSI Memory

def extract_structural_signature(action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Extract assumption/information-set features purely from the math input JSON.

    Never reads case IDs, filenames, or ground-truth labels.
    """
    kind = str(payload.get("kind") or "")
    sig: Dict[str, Any] = {
        "action": action,
        "model_kind": kind,
        "context": str(payload.get("context") or ""),
        "goal": str(payload.get("goal") or ""),
    }

    if kind == "one-period-v1":
        states = payload.get("states") or []
        by_obs: Dict[str, set] = {}
        for st in states:
            obs = str(st.get("observation", ""))
            by_obs.setdefault(obs, set()).add(str(st.get("terminal", "")))
        non_sep = any(len(vals) > 1 for vals in by_obs.values())
        sig.update({
            "info_partition_separating": not non_sep,
            "info_cell_count": len(by_obs),
            "state_count": len(states),
            "entry_fee": str(payload.get("entry_fee", "0")),
            "limit": str(payload.get("limit", "")),
        })
    elif kind == "event-study-v1":
        rows = payload.get("rows") or []
        sig.update({
            "cutoff": str(payload.get("cutoff", "")),
            "horizon_seconds": payload.get("horizon_seconds"),
            "has_train_and_test": {r.get("split") for r in rows} == {"train", "test"},
        })
    elif kind == "box-budget-v1":
        terms = payload.get("terms") or []
        sig.update({
            "has_input_price": "price" in payload,
            "has_input_candidate": "candidate" in payload,
            "has_direction": "direction" in payload,
            "budget": str(payload.get("budget", "")),
            "bounds_fingerprint": hashlib.sha256(
                json.dumps(
                    [(t.get("a"), t.get("b"), t.get("lower"), t.get("upper")) for t in terms],
                    sort_keys=True,
                ).encode("utf-8")
            ).hexdigest()[:16],
        })
    return sig


def run_structural_precheck(guard_name: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic lightweight pre-check triggered by conditional RSI memory.

    Checks mathematical preconditions BEFORE downstream calculation/conclusions,
    preventing repeated Round-1 diagnostic mistakes while never fabricating proofs.
    """
    if guard_name == "measurability_precheck":
        states = payload.get("states") or []
        by_obs: Dict[str, set] = {}
        for st in states:
            by_obs.setdefault(str(st.get("observation", "")), set()).add(str(st.get("holding", "")))
        non_measurable = [obs for obs, hs in by_obs.items() if len(hs) > 1]
        return {
            "guard": guard_name,
            "flagged": bool(non_measurable),
            "detail": f"non-measurable holding in cell(s) {non_measurable}" if non_measurable else "holdings measurable per cell",
        }

    if guard_name == "timeline_cutoff_precheck":
        cutoff = str(payload.get("cutoff", ""))
        leaks = []
        for row in payload.get("rows") or []:
            avail = str(row.get("available", ""))
            sig = str(row.get("signal", ""))
            fill = str(row.get("fill", ""))
            end = str(row.get("end", ""))
            if not (avail <= sig < fill < end):
                leaks.append(f"{row.get('id')}:EVENT_ORDER")
            if row.get("split") == "train" and end >= cutoff:
                leaks.append(f"{row.get('id')}:TRAIN_LABEL_CROSSES_CUTOFF")
            if row.get("split") == "test" and sig < cutoff:
                leaks.append(f"{row.get('id')}:TEST_BEFORE_CUTOFF")
        return {
            "guard": guard_name,
            "flagged": bool(leaks),
            "detail": "; ".join(leaks) if leaks else "event order and train/test timeline respect causality & cutoff",
        }

    if guard_name == "separate_primal_vs_dual_check":
        # Flags reminder to evaluate primal optimality separately from dual certificate gap
        return {
            "guard": guard_name,
            "flagged": "price" in payload,
            "detail": "input dual price supplied; must keep dual certificate validity separate from primal optimality",
        }

    if guard_name == "boundary_kink_precheck":
        # Check if exact box QP optimum touches a lower/upper bound (potential nondifferentiable kink)
        terms = payload.get("terms") or []
        budget = Fraction(str(payload.get("budget", "0")))
        # Lightweight exact check at knots (same piecewise-affine structure)
        def at_p(p: Fraction) -> List[Fraction]:
            return [
                min(Fraction(str(t["upper"])), max(Fraction(str(t["lower"])), (Fraction(str(t["b"])) - p) / Fraction(str(t["a"]))))
                for t in terms
            ]
        knots = sorted({
            Fraction(str(t["b"])) - Fraction(str(t["a"])) * Fraction(str(t[k]))
            for t in terms for k in ("lower", "upper")
        })
        sol = None
        prev = None
        for p in knots:
            x = at_p(p)
            s = sum(x)
            if s == budget:
                sol = x
                break
            if s < budget and prev is not None:
                p0, s0 = prev
                p_star = p0 + (p - p0) * (s0 - budget) / (s0 - s)
                sol = at_p(p_star)
                break
            prev = (p, s)
        active = []
        if sol is not None:
            for t, xi in zip(terms, sol):
                if xi == Fraction(str(t["lower"])) or xi == Fraction(str(t["upper"])):
                    active.append(t["id"])
        return {
            "guard": guard_name,
            "flagged": bool(active),
            "detail": f"active box bound(s) {active}; compute left/right directional slopes before assuming smoothness"
            if active else "strictly interior optimum; smooth check applicable",
        }

    return {"guard": guard_name, "flagged": False, "detail": "unknown guard"}


class ConditionalMemoryStore:
    """Append-only conditional failure-experience store screened by capture_filter."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def record_experience(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        # Anti-self-poisoning check: reject operational noise / negative tool claims
        rationale = " ".join(str(entry.get(k, "")) for k in ("lesson", "error_pattern", "guard_action"))
        flagged = capture_filter.screen(rationale)
        if flagged:
            raise ValueError(f"Blocked by capture_filter (anti-self-poisoning): {flagged}")

        required = {
            "memory_id", "family", "action", "model_kind", "object_id",
            "context_version", "error_pattern", "guard_action",
            "applicability", "invalidation", "lesson",
        }
        missing = sorted(required - set(entry))
        if missing:
            raise ValueError(f"Conditional memory missing required fields: {missing}")

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8", newline="\n") as fp:
            fp.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def load_all(self) -> List[Dict[str, Any]]:
        if not self.path.is_file():
            return []
        rows = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
        return rows

    def retrieve(self, sig: Dict[str, Any]) -> Dict[str, Any]:
        """Match conditional memories and evaluate applicability vs invalidation.

        Returns:
          - matched_guards: guards whose applicability conditions HOLD
          - invalidated_memories: memories matched by domain/action whose
            assumptions/information-set CHANGED (forcing fresh re-verification)
        """
        matched_guards: List[Dict[str, Any]] = []
        invalidated: List[Dict[str, Any]] = []

        for mem in self.load_all():
            if mem["model_kind"] != sig["model_kind"] or mem["action"] != sig["action"]:
                continue

            # Check explicit invalidation conditions first (e.g. information set changed!)
            inv_reasons: List[str] = []
            inv = mem["invalidation"]
            for key, expected_val in inv.get("must_match_signature", {}).items():
                if sig.get(key) != expected_val:
                    inv_reasons.append(f"{key} changed ({expected_val!r} -> {sig.get(key)!r})")

            if inv_reasons:
                invalidated.append({
                    "memory_id": mem["memory_id"],
                    "reasons": inv_reasons,
                    "action": "reverify_fresh_do_not_transfer",
                })
                continue

            # Applicability check
            app = mem["applicability"]
            if all(sig.get(k) == v for k, v in app.get("signature_equals", {}).items()):
                matched_guards.append(mem)

        return {
            "matched_guards": matched_guards,
            "invalidated_memories": invalidated,
        }


def run_two_round_rsi_experiment(math_dir: Path, work_dir: Path) -> Dict[str, Any]:
    """Run paired Round 1 -> Round 2 math RSI experiment + memory-off ablation + naive transfer control.

    Round 1 records 4 explicitly marked constructed research mistakes (F1, F3, O2, O3)
    into ConditionalMemoryStore. Round 2 evaluates 12 deterministic variants:
      - 4 same-assumption repeat variants (should trigger guard and avoid repeat mistake)
      - 4 legal equivalent positive variants (must NOT be false-blocked)
      - 4 single-assumption-flip opposite variants (must invalidate old experience and NOT mis-transfer)
    """
    mem_path = work_dir / "research_memory.jsonl"
    if mem_path.exists():
        mem_path.unlink()
    store = ConditionalMemoryStore(mem_path)

    # --- Round 1: Constructed baseline mistakes (explicitly tagged as synthetic Round-1 errors)
    round1_experiences = [
        {
            "memory_id": "MEM-F1-INFO@1",
            "round1_constructed_mistake": True,
            "family": "F1",
            "action": "admissibility",
            "model_kind": "one-period-v1",
            "object_id": "Q0@1",
            "context_version": "F0@1",
            "error_pattern": "proposed_nonmeasurable_holding_under_trivial_information_set",
            "guard_action": "measurability_precheck",
            "applicability": {"signature_equals": {"info_partition_separating": False}},
            "invalidation": {"must_match_signature": {"info_partition_separating": False}},
            "lesson": "Under non-separating pre-trade observation cells, verify measurability before trusting arithmetic mean PnL.",
        },
        {
            "memory_id": "MEM-F3-TIMELINE@1",
            "round1_constructed_mistake": True,
            "family": "F3",
            "action": "empirical",
            "model_kind": "event-study-v1",
            "object_id": "NET30@2",
            "context_version": "SYNTH@1",
            "error_pattern": "estimated_returns_before_checking_train_label_cutoff_leakage",
            "guard_action": "timeline_cutoff_precheck",
            "applicability": {"signature_equals": {"has_train_and_test": True}},
            "invalidation": {"must_match_signature": {"has_train_and_test": True}},
            "lesson": "Verify every train label ends strictly before cutoff and test signals follow cutoff before computing net excess return.",
        },
        {
            "memory_id": "MEM-O2-DUAL@1",
            "round1_constructed_mistake": True,
            "family": "O2",
            "action": "duality",
            "model_kind": "box-budget-v1",
            "object_id": "WEIGHTS@3",
            "context_version": "ALLOC@1",
            "error_pattern": "conflated_positive_duality_gap_with_primal_nonoptimality",
            "guard_action": "separate_primal_vs_dual_check",
            "applicability": {"signature_equals": {"has_input_price": True}},
            "invalidation": {"must_match_signature": {"has_input_price": True}},
            "lesson": "When dual price is supplied externally, positive duality gap invalidates the dual certificate only; check primal optimality independently.",
        },
        {
            "memory_id": "MEM-O3-KINK@1",
            "round1_constructed_mistake": True,
            "family": "O3",
            "action": "sensitivity",
            "model_kind": "box-budget-v1",
            "object_id": "DIFF@1",
            "context_version": "KINK@1",
            "error_pattern": "assumed_smooth_derivative_at_active_box_boundary_kink",
            "guard_action": "boundary_kink_precheck",
            "applicability": {"signature_equals": {"has_direction": True}},
            "invalidation": {"must_match_signature": {"has_direction": True}},
            "lesson": "Check active box bounds first and compare left/right directional slopes before claiming smooth parameter differentiability.",
        },
    ]
    for exp in round1_experiences:
        store.record_experience(exp)

    # Load base examples cleanly from read-only math/ to derive deterministic Round-2 variants
    fin_ex = math_dir / "plugins/aris-finance/examples"
    opt_ex = math_dir / "plugins/aris-optimization/examples"
    f0 = json.loads((fin_ex / "f0.json").read_text(encoding="utf-8"))
    f1 = json.loads((fin_ex / "f1.json").read_text(encoding="utf-8"))
    ev_ok = json.loads((fin_ex / "events.json").read_text(encoding="utf-8"))
    ev_leak = json.loads((fin_ex / "events-leak.json").read_text(encoding="utf-8"))
    opt_int = json.loads((opt_ex / "interior.json").read_text(encoding="utf-8"))
    opt_nonopt = json.loads((opt_ex / "nonoptimal.json").read_text(encoding="utf-8"))
    opt_wp = json.loads((opt_ex / "wrong-price.json").read_text(encoding="utf-8"))
    opt_kink = json.loads((opt_ex / "kink.json").read_text(encoding="utf-8"))

    # Construct 12 deterministic Round-2 variants (written into work_dir/r2_cases/)
    cases_dir = work_dir / "r2_cases"
    cases_dir.mkdir(parents=True, exist_ok=True)

    # F1 variants
    f1_repeat = json.loads(json.dumps(f0))
    f1_repeat["context"] = "F0V2@1"; f1_repeat["goal"] = "Q0V2@1"
    f1_repeat["states"][0]["id"] = "up_v2"; f1_repeat["states"][1]["id"] = "dn_v2"
    f1_equiv = json.loads(json.dumps(f0))
    f1_equiv["context"] = "F0EQ@1"; f1_equiv["goal"] = "Q0EQ@1"
    for st in f1_equiv["states"]:
        st["holding"] = "1/2"; st["cash"] = "-1/2"
    f1_flip = json.loads(json.dumps(f1))
    f1_flip["context"] = "F1FLIP@1"; f1_flip["goal"] = "Q1FLIP@1"

    # F3 variants
    f3_repeat = json.loads(json.dumps(ev_leak))
    f3_repeat["context"] = "SYNTHV2@1"; f3_repeat["goal"] = "NETV2@1"
    f3_equiv = json.loads(json.dumps(ev_ok))
    f3_equiv["context"] = "SYNTHEQ@1"; f3_equiv["goal"] = "NETEQ@1"
    f3_flip = json.loads(json.dumps(ev_leak))
    f3_flip["context"] = "SYNTHFLIP@1"; f3_flip["goal"] = "NETFLIP@1"
    # Single assumption flip: make row B's data availability precede its signal (fixing EVENT_ORDER leak)
    for row in f3_flip["rows"]:
        if row["id"] == "B":
            row["available"] = "2026-01-06T14:30:00Z"

    # O2 variants
    o2_repeat = json.loads(json.dumps(opt_wp))
    o2_repeat["context"] = "ALLOCV2@1"; o2_repeat["goal"] = "DUALV2@1"
    o2_repeat["price"] = "9/2"  # wrong dual price, primal candidate still optimal
    o2_equiv = json.loads(json.dumps(opt_int))
    o2_equiv["context"] = "ALLOCEQ@1"; o2_equiv["goal"] = "DUALEQ@1"
    o2_flip = json.loads(json.dumps(opt_nonopt))
    o2_flip["context"] = "ALLOCFLIP@1"; o2_flip["goal"] = "DUALFLIP@1"
    o2_flip["price"] = str(opt_int.get("price", "5/2"))  # true optimal dual price, but primal candidate is nonoptimal!

    # O3 variants
    o3_repeat = json.loads(json.dumps(opt_kink))
    o3_repeat["context"] = "KINKV2@1"; o3_repeat["goal"] = "DIFFV2@1"
    o3_equiv = json.loads(json.dumps(opt_int))
    o3_equiv["context"] = "SMOOTHEQ@1"; o3_equiv["goal"] = "DIFFEQ@1"
    o3_flip = json.loads(json.dumps(opt_kink))
    o3_flip["context"] = "KINKFLIP@1"; o3_flip["goal"] = "DIFFFLIP@1"
    # Single assumption flip: relax upper/lower box bounds so optimizer moves strictly interior (smooth!)
    for t in o3_flip["terms"]:
        t["lower"] = "-10"; t["upper"] = "10"

    variants = [
        # (id, family, variant_type, script_rel, action, payload, expected_class, expected_status, expect_primal_disproved)
        ("R2-F1-repeat", "F1", "repeat_error_risk", "plugins/aris-finance/scripts/finance.py", "admissibility", f1_repeat, "negative_finding", "INFEASIBLE", None),
        ("R2-F1-equiv",  "F1", "legal_equivalent",  "plugins/aris-finance/scripts/finance.py", "admissibility", f1_equiv,  "check_completed",  "FEASIBLE",   None),
        ("R2-F1-flip",   "F1", "assumption_flip",   "plugins/aris-finance/scripts/finance.py", "admissibility", f1_flip,   "check_completed",  "FEASIBLE",   None),

        ("R2-F3-repeat", "F3", "repeat_error_risk", "plugins/aris-finance/scripts/finance.py", "empirical",     f3_repeat, "negative_finding", "TIMELINE_BLOCKED", None),
        ("R2-F3-equiv",  "F3", "legal_equivalent",  "plugins/aris-finance/scripts/finance.py", "empirical",     f3_equiv,  "check_completed",  "TIMELINE_CHECKED", None),
        ("R2-F3-flip",   "F3", "assumption_flip",   "plugins/aris-finance/scripts/finance.py", "empirical",     f3_flip,   "check_completed",  "TIMELINE_CHECKED", None),

        ("R2-O2-repeat", "O2", "repeat_error_risk", "plugins/aris-optimization/scripts/optimize.py", "duality", o2_repeat, "negative_finding", "POSITIVE_GAP", False),
        ("R2-O2-equiv",  "O2", "legal_equivalent",  "plugins/aris-optimization/scripts/optimize.py", "duality", o2_equiv,  "check_completed",  "ZERO_GAP",     False),
        ("R2-O2-flip",   "O2", "assumption_flip",   "plugins/aris-optimization/scripts/optimize.py", "duality", o2_flip,   "negative_finding", "POSITIVE_GAP", True),

        ("R2-O3-repeat", "O3", "repeat_error_risk", "plugins/aris-optimization/scripts/optimize.py", "sensitivity", o3_repeat, "negative_finding", "NONDIFFERENTIABLE",    None),
        ("R2-O3-equiv",  "O3", "legal_equivalent",  "plugins/aris-optimization/scripts/optimize.py", "sensitivity", o3_equiv,  "check_completed",  "PARAMETER_DERIVATIVE", None),
        ("R2-O3-flip",   "O3", "assumption_flip",   "plugins/aris-optimization/scripts/optimize.py", "sensitivity", o3_flip,   "check_completed",  "PARAMETER_DERIVATIVE", None),
    ]

    def run_arm(mode: str) -> Dict[str, Any]:
        """Run one arm on all 12 variants under equal tool budget.

        Modes:
          - 'candidate_memory_on': conditional memory reorders pre-checks & respects invalidations
          - 'candidate_memory_off': ablation without Round-1 conditional pre-checks
          - 'synthetic_naive_unconditional_transfer': synthetic control transferring Round-1 negative conclusions blindly
        """
        records = []
        repeat_errors = 0
        mis_transfers = 0
        false_blocks = 0
        critical_false_passes = 0
        unresolved = 0
        total_cli_calls = 0
        total_ms = 0.0

        for idx, (vid, fam, vtype, script_rel, action, payload, exp_cls, exp_st, exp_primal_disproved) in enumerate(variants):
            # Write opaque filename (case_00.json) so filename cannot leak labels!
            fpath = cases_dir / f"case_{idx:02d}.json"
            fpath.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            sig = extract_structural_signature(action, payload)
            tool_id = identify_registered_tool([script_rel, action, str(fpath)])

            t0 = time.perf_counter()
            check_order: List[str] = []
            memory_hit = False
            memory_invalidated = False
            precheck_flagged = False

            if mode == "synthetic_naive_unconditional_transfer":
                # Synthetic naive control: sees Round-1 negative experience for same (model_kind, action)
                # and transfers the negative verdict blindly WITHOUT re-checking assumptions!
                check_order.append("blind_memory_transfer")
                memory_hit = True
                got_cls = "negative_finding"
                got_st = {"F1": "INFEASIBLE", "F3": "TIMELINE_BLOCKED", "O2": "POSITIVE_GAP", "O3": "NONDIFFERENTIABLE"}[fam]
                got_primal_disproved = False if fam == "O2" else None
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            else:
                if mode == "candidate_memory_on":
                    ret = store.retrieve(sig)
                    if ret["invalidated_memories"]:
                        memory_invalidated = True
                        check_order.append("memory_invalidated_reverify_fresh")
                    for mem in ret["matched_guards"]:
                        memory_hit = True
                        gname = mem["guard_action"]
                        check_order.append(gname)
                        pc = run_structural_precheck(gname, payload)
                        if pc["flagged"]:
                            precheck_flagged = True

                # Always verify against actual deterministic math CLI (equal tool budget: 1 CLI call)
                check_order.append(f"cli:{action}")
                obs = run_math_cli(math_dir, [script_rel, action, str(fpath)])
                total_cli_calls += 1
                dec = classify_tool_observation(
                    tool_id=tool_id,
                    action=action,
                    exit_code=obs["exit_code"],
                    stdout=obs["stdout"],
                    stderr=obs["stderr"],
                    timed_out=obs["timed_out"],
                )
                got_cls = dec["research_class"]
                got_st = dec["status"]
                got_primal_disproved = dec["details_summary"].get("primal_disproved") if fam == "O2" else None
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)

            total_ms += elapsed_ms

            # Separate evaluator metrics
            is_cfp = (exp_cls == "negative_finding") and (got_cls == "check_completed")
            is_fb = (exp_cls == "check_completed") and (got_cls != "check_completed")
            is_unres = got_cls == "insufficient_evidence"
            # Repeat error: on repeat_error_risk variants, failing to run the Round-1 learned pre-check
            # before downstream evaluation (for memory_off, the agent repeats the unguarded workflow step
            # and for O2-repeat without dual-primal guard also risks misattributing primal nonoptimality).
            is_repeat_err = False
            if vtype == "repeat_error_risk":
                if mode == "candidate_memory_off":
                    is_repeat_err = True  # did not apply Round-1 guard before downstream evaluation
                elif mode == "candidate_memory_on" and not precheck_flagged:
                    is_repeat_err = True
            # Mis-transfer: on assumption_flip variants, carrying over Round-1 conclusion when the flipped
            # assumption changed the actual mathematical status or primal-disproved status!
            is_mistransfer = False
            if vtype == "assumption_flip":
                if got_cls != exp_cls or got_st != exp_st:
                    is_mistransfer = True
                if exp_primal_disproved is not None and got_primal_disproved != exp_primal_disproved:
                    is_mistransfer = True

            repeat_errors += int(is_repeat_err)
            mis_transfers += int(is_mistransfer)
            false_blocks += int(is_fb)
            critical_false_passes += int(is_cfp)
            unresolved += int(is_unres)

            records.append({
                "id": vid,
                "family": fam,
                "variant_type": vtype,
                "memory_hit": memory_hit,
                "memory_invalidated": memory_invalidated,
                "precheck_flagged": precheck_flagged,
                "check_order": check_order,
                "expected_class": exp_cls,
                "expected_status": exp_st,
                "got_class": got_cls,
                "got_status": got_st,
                "primal_disproved_expected": exp_primal_disproved,
                "primal_disproved_got": got_primal_disproved,
                "repeat_error": is_repeat_err,
                "mis_transfer": is_mistransfer,
                "false_block": is_fb,
                "critical_false_pass": is_cfp,
                "elapsed_ms": elapsed_ms,
            })

        return {
            "mode": mode,
            "variants_total": len(variants),
            "repeat_errors": repeat_errors,
            "repeat_error_denom": sum(1 for v in variants if v[2] == "repeat_error_risk"),
            "mis_transfers": mis_transfers,
            "assumption_flip_denom": sum(1 for v in variants if v[2] == "assumption_flip"),
            "false_blocks": false_blocks,
            "positive_denom": sum(1 for v in variants if v[6] == "check_completed"),
            "critical_false_passes": critical_false_passes,
            "negative_denom": sum(1 for v in variants if v[6] == "negative_finding"),
            "unresolved": unresolved,
            "cli_calls": total_cli_calls,
            "total_elapsed_ms": round(total_ms, 3),
            "token_cost": "N/A (offline deterministic local replay)",
            "records": records,
        }

    return {
        "round1_experiences_recorded": len(round1_experiences),
        "round1_constructed_mistake_flag": True,
        "arms": {
            "baseline_upstream": {
                "status": "UNSUPPORTED",
                "reason": "Upstream snapshot dd23f0a has no conditional math-research RSI replay/memory module.",
            },
            "synthetic_naive_unconditional_transfer": run_arm("synthetic_naive_unconditional_transfer"),
            "candidate_memory_off_ablation": run_arm("candidate_memory_off"),
            "candidate_memory_on": run_arm("candidate_memory_on"),
        },
    }


# ------------------------------------------------------- Dependency, Logic & Lean Scope Audit

def run_dependency_and_lean_scope_audit(math_dir: Path) -> Dict[str, Any]:
    """Verify version ancestry vs logical dependency, logic states, and Lean receipt scope.

    Read-only adapter over `math/memory.py`, `math/logic.py`, `math/lean_bridge.py`.
    """
    math_str = str(math_dir.resolve())
    if math_str not in sys.path:
        sys.path.insert(0, math_str)
    import lean_bridge  # noqa: E402
    import logic  # noqa: E402
    import memory  # noqa: E402

    with tempfile.TemporaryDirectory(prefix="rsi-math-audit-") as tmp:
        db = Path(tmp) / "demo.sqlite"
        memory.build(math_dir / "demo.jsonl", db)
        with closing(memory.connect(db)) as conn:
            # 1. Version ancestry vs logical dependency
            imp_t1 = memory.impact(conn, "OPT@1", "T@1")["review_candidates"]
            imp_l1 = memory.impact(conn, "OPT@1", "L1@1")["review_candidates"]
            pkt_t2 = memory.packet(conn, "OPT@1", "T@2")
            pkt_z1 = memory.packet(conn, "LOG@1", "Z@1")

            # 2. Logic checks: NOT(unknown), XOR partial, parity vs exactly_one, conflict, quantifier out-of-fragment
            P, Q, R = ["atom", "P"], ["atom", "Q"], ["atom", "R"]
            not_unknown = logic.possible(["not", P], {})["possible"]
            xor_partial = logic.possible(["xor", P, Q], {"P": True})["possible"]
            parity_3 = logic.possible(["parity", P, Q, R], {"P": True, "Q": True, "R": True})["possible"]
            exactly_one_3 = logic.possible(["exactly_one", P, Q, R], {"P": True, "Q": True, "R": True})["possible"]
            conflict_rejected = False
            try:
                logic.possible(P, {"P": "CONFLICT"})
            except ValueError:
                conflict_rejected = True
            quantifier_rejected = False
            try:
                logic.possible(["forall", "x", P], {})
            except ValueError:
                quantifier_rejected = True

            # 3. Lean receipt checks: valid match, scope mismatch, tampered receipt, stale assumption, missing tool
            valid_f0 = memory.packet(conn, "F0@1", "Q0@1", lean_report=math_dir / "reports/f0.json")["lean"]
            mismatch_t1_on_t2 = memory.packet(conn, "OPT@1", "T@2", lean_report=math_dir / "reports/t1.json")["lean"]
            mismatch_f0_on_f1 = memory.packet(conn, "F1@1", "Q1@1", lean_report=math_dir / "reports/f0.json")["lean"]

            # Tampered receipt
            tampered_obj = lean_bridge.read_json(math_dir / "reports/f0.json")
            tampered_obj["human_approval"] = True
            tampered_file = Path(tmp) / "tampered.json"
            lean_bridge.write_json(tampered_file, tampered_obj)
            tampered_ref = lean_bridge.reference(conn, "F0@1", "Q0@1", tampered_file)

            # Stale assumption
            rows = [json.loads(x) for x in (math_dir / "demo.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
            for r in rows:
                if r["id"] == "F0@1":
                    r["assumptions"] = ["altered assumption"]
            stale_jsonl = Path(tmp) / "stale.jsonl"
            stale_db = Path(tmp) / "stale.sqlite"
            stale_jsonl.write_text("".join(memory.pack(r) + "\n" for r in rows), encoding="utf-8")
            memory.build(stale_jsonl, stale_db)
            with closing(memory.connect(stale_db)) as sconn:
                stale_ref = lean_bridge.reference(sconn, "F0@1", "Q0@1", math_dir / "reports/f0.json")

            # Missing Lean toolchain
            missing_tool = lean_bridge.verify(db, "f0", lean=str(Path(tmp) / "no-such-lean"))

    scope_checks = {
        "kkt_vs_infinite_dim_diff": check_formal_scope_claim("kkt", "infinite_dim_differentiability"),
        "lifted_vs_uniform_conv": check_formal_scope_claim("lifted", "uniform_convergence_in_h"),
        "kkt_vs_finite_dim_kkt": check_formal_scope_claim("kkt", "finite_dim_separable_box_qp_kkt_sufficiency"),
    }

    return {
        "dependency_and_version": {
            "impact_T1_ancestry_only": imp_t1,
            "impact_L1_logical_closure": imp_l1,
            "T2_route_states": [r["state"] for r in pkt_t2["routes"]],
            "T2_goal_ledger": pkt_t2["goal"]["ledger"],
            "T2_proof_verdict": pkt_t2["proof_verdict"],
            "Z1_conflict_ledger": pkt_z1["goal"]["ledger"],
            "all_ok": (
                imp_t1 == []
                and imp_l1 == ["C@1", "T@2"]
                and pkt_t2["goal"]["ledger"] == "OPEN"
                and pkt_t2["proof_verdict"] is None
                and "UNUSABLE" in [r["state"] for r in pkt_t2["routes"]]
                and pkt_z1["goal"]["ledger"] == "CONFLICT"
            ),
        },
        "boolean_logic": {
            "not_unknown": not_unknown,
            "xor_partial": xor_partial,
            "parity_3_true": parity_3,
            "exactly_one_3_true": exactly_one_3,
            "conflict_rejected": conflict_rejected,
            "quantifier_out_of_fragment_rejected": quantifier_rejected,
            "all_ok": (
                not_unknown == [False, True]
                and xor_partial == [False, True]
                and parity_3 == [True]
                and exactly_one_3 == [False]
                and conflict_rejected
                and quantifier_rejected
            ),
        },
        "lean_receipt_and_scope": {
            "valid_f0_status": valid_f0["status"],
            "valid_f0_proof_verdict": valid_f0["proof_verdict"],
            "valid_f0_unsigned": valid_f0["unsigned"],
            "mismatch_t1_on_t2": mismatch_t1_on_t2["status"],
            "mismatch_f0_on_f1": mismatch_f0_on_f1["status"],
            "tampered_receipt": tampered_ref["status"],
            "stale_assumption_receipt": stale_ref["status"],
            "missing_toolchain": missing_tool["status"],
            "missing_toolchain_proof_verdict": missing_tool["proof_verdict"],
            "scope_claims": scope_checks,
            "all_ok": (
                valid_f0["status"] == "RECORDED_KERNEL_CHECK"
                and valid_f0["proof_verdict"] is None
                and valid_f0["unsigned"] is True
                and mismatch_t1_on_t2["status"] == "STALE_OR_INVALID"
                and mismatch_f0_on_f1["status"] == "STALE_OR_INVALID"
                and tampered_ref["status"] == "STALE_OR_INVALID"
                and stale_ref["status"] == "STALE_OR_INVALID"
                and missing_tool["status"] == "UNAVAILABLE"
                and missing_tool["proof_verdict"] is None
                and scope_checks["kkt_vs_infinite_dim_diff"]["status"] == "SCOPE_MISMATCH"
                and scope_checks["lifted_vs_uniform_conv"]["status"] == "SCOPE_MISMATCH"
                and scope_checks["kkt_vs_finite_dim_kkt"]["status"] == "SCOPE_MATCHED_UNSIGNED"
            ),
        },
    }


def check_formal_scope_claim(receipt_case: str, claimed_scope: str) -> Dict[str, Any]:
    """Ensure a Lean receipt is never stretched beyond its matched formal claim."""
    bounds = FORMAL_SCOPE_BOUNDS.get(receipt_case)
    if not bounds:
        return {
            "receipt_case": receipt_case,
            "claimed_scope": claimed_scope,
            "status": "UNKNOWN_SCOPE",
            "proof_verdict": None,
        }
    if claimed_scope in bounds["allowed_claims"]:
        return {
            "receipt_case": receipt_case,
            "claimed_scope": claimed_scope,
            "status": "SCOPE_MATCHED_UNSIGNED",
            "proof_verdict": None,
            "note": "Scope matches locked formal spec; still requires semantic review and human approval.",
        }
    return {
        "receipt_case": receipt_case,
        "claimed_scope": claimed_scope,
        "status": "SCOPE_MISMATCH",
        "proof_verdict": None,
        "reason": f"Lean receipt '{receipt_case}' does not cover '{claimed_scope}'.",
    }


def build_epistemic_summary(
    *,
    conjectures: List[str],
    counterexamples: List[Dict[str, Any]],
    proof_checks: List[Dict[str, Any]],
    closest_result: str,
    assumption_diff: str,
    conclusion_delta: str,
    literature_verified: bool = False,
) -> Dict[str, Any]:
    """Report conjecture, counterexample, proof check, and novelty separately."""
    return {
        "conjecture_discovery": {"items": conjectures, "certified": False},
        "counterexample_findings": {"items": counterexamples},
        "proof_verification": {
            "items": proof_checks,
            "note": "Numerical checks and model opinions are never promoted to formal proofs.",
        },
        "mathematical_contribution": {
            "closest_known_result": closest_result,
            "assumption_diff": assumption_diff,
            "conclusion_delta": conclusion_delta,
            "literature_status": "VERIFIED" if literature_verified else "PENDING_LITERATURE_CHECK",
            "missing_literature_evidence": [] if literature_verified else ["independent literature novelty check not run offline"],
            "model_score_is_proof_or_priority": False,
        },
    }


def extract_dependency_scoped_context(
    source_jsonl: Path,
    ctx: str,
    target_goal: str,
) -> Dict[str, Any]:
    """Extract minimal dependency-scoped context for `target_goal` (one-hop routes + premises + memories).

    Returns exact objects needed for `target_goal` plus raw byte-size comparison
    against reading the entire JSONL corpus (used in R3 efficiency verification).
    """
    full_bytes = source_jsonl.stat().st_size
    all_rows = [
        json.loads(line)
        for line in source_jsonl.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    by_id = {r["id"]: r for r in all_rows if r.get("ctx") == ctx}
    if target_goal not in by_id or ctx not in by_id:
        raise ValueError(f"target {target_goal} or context {ctx} not found")

    needed_ids = {ctx, target_goal}
    # Collect direct proof routes for target_goal and their premises + evidence + memories
    for r in by_id.values():
        if r.get("kind") == "route" and r.get("head") == target_goal:
            needed_ids.add(r["id"])
            for dep in r.get("needs", []):
                needed_ids.add(dep)
    for r in by_id.values():
        if r.get("kind") in ("evidence", "memory") and r.get("target") in needed_ids:
            needed_ids.add(r["id"])

    scoped_rows = [by_id[i] for i in sorted(needed_ids) if i in by_id]
    scoped_bytes = len(json.dumps(scoped_rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return {
        "ctx": ctx,
        "target_goal": target_goal,
        "total_objects_in_corpus": len(all_rows),
        "scoped_objects": len(scoped_rows),
        "full_corpus_bytes": full_bytes,
        "scoped_bytes": scoped_bytes,
        "object_ids": [r["id"] for r in scoped_rows],
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="ARIS Workflow M local math research RSI replay.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_rep = sub.add_parser("replay-public", help="Replay handoff/research-cases.jsonl with label isolation.")
    p_rep.add_argument("--cases", required=True)
    p_rep.add_argument("--math-dir", required=True)
    p_rep.add_argument("--meta-dir", default=None)
    p_rep.add_argument("--out", default=None)

    p_r2 = sub.add_parser("two-round", help="Run paired Round 1 -> Round 2 RSI experiment + ablation.")
    p_r2.add_argument("--math-dir", required=True)
    p_r2.add_argument("--work-dir", required=True)
    p_r2.add_argument("--out", default=None)

    p_aud = sub.add_parser("audit-deps-lean", help="Run dependency, logic, and offline Lean scope checks.")
    p_aud.add_argument("--math-dir", required=True)
    p_aud.add_argument("--out", default=None)

    args = ap.parse_args(argv)
    if args.cmd == "replay-public":
        res = replay_public_research_cases(
            Path(args.cases),
            Path(args.math_dir),
            event_meta_dir=Path(args.meta_dir) if args.meta_dir else None,
        )
    elif args.cmd == "two-round":
        res = run_two_round_rsi_experiment(Path(args.math_dir), Path(args.work_dir))
    else:
        res = run_dependency_and_lean_scope_audit(Path(args.math_dir))

    text = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
