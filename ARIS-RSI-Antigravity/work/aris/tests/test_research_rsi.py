#!/usr/bin/env python3
"""Tests for tools/meta_opt/research_rsi.py:
- Label-isolated public 14-case math CLI replay (finance + optimization + X1/X2)
- Synthetic naive nonzero-exit baseline vs structured classifier (+ timeout/malformed/unknown tool)
- Paired Round 1 -> Round 2 conditional RSI experiment + memory-off ablation + naive transfer control
- Cross-proposition dependency vs ancestry, Boolean logic states, and offline Lean scope/freshness checks
- Epistemic 4-axis reporting & anti-self-poisoning screening of conditional memory
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

CANDIDATE = Path(__file__).resolve().parents[1]
TOOLS_META = CANDIDATE / "tools" / "meta_opt"
sys.path.insert(0, str(TOOLS_META))

import research_rsi as rrsi  # noqa: E402


def _find_package_root() -> Path | None:
    env_root = os.environ.get("ARIS_HANDOFF_ROOT")
    if env_root and (Path(env_root) / "math").is_dir():
        return Path(env_root)
    cand = CANDIDATE.parent.parent
    if (cand / "math").is_dir() and (cand / "handoff").is_dir():
        return cand
    return None


PKG_ROOT = _find_package_root()
MATH_DIR = (PKG_ROOT / "math") if PKG_ROOT else None
CASES_JSONL = (PKG_ROOT / "handoff" / "research-cases.jsonl") if PKG_ROOT else None


class ToolClassificationFaultVariantTests(unittest.TestCase):
    """Verify timeout, malformed output, unknown tool, and exit-status mismatch never fake counterexamples."""

    def test_timeout_malformed_unknown_tool_and_mismatch(self):
        t_out = rrsi.classify_tool_observation(
            tool_id="aris-finance/finance.py", action="admissibility",
            exit_code=None, stdout="", timed_out=True,
        )
        self.assertEqual(t_out["research_class"], "tool_fault")
        self.assertEqual(t_out["status"], "TIMEOUT")
        self.assertIsNone(t_out["proof_verdict"])

        mal = rrsi.classify_tool_observation(
            tool_id="aris-finance/finance.py", action="admissibility",
            exit_code=1, stdout="Traceback (most recent call last): broken",
        )
        self.assertEqual(mal["research_class"], "tool_fault")
        self.assertEqual(mal["status"], "MALFORMED_OUTPUT")

        unk = rrsi.classify_tool_observation(
            tool_id="unregistered:other_solver.py", action="solve",
            exit_code=1, stdout='{"status":"INFEASIBLE","proof_verdict":null}',
        )
        self.assertEqual(unk["research_class"], "tool_fault")
        self.assertEqual(unk["status"], "UNKNOWN_TOOL_NONZERO")

        mismatch = rrsi.classify_tool_observation(
            tool_id="aris-finance/finance.py", action="admissibility",
            exit_code=0,
            stdout=json.dumps({"status": "INFEASIBLE", "model_kind": "one-period-v1",
                               "script_sha256": "a" * 64, "proof_verdict": None}),
        )
        self.assertEqual(mismatch["research_class"], "tool_fault")
        self.assertEqual(mismatch["status"], "EXIT_STATUS_MISMATCH")

    def test_conditional_memory_blocks_self_poisoning_operational_noise(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = rrsi.ConditionalMemoryStore(Path(tmp) / "mem.jsonl")
            with self.assertRaises(ValueError):
                store.record_experience({
                    "memory_id": "BAD-1", "family": "F1", "action": "admissibility",
                    "model_kind": "one-period-v1", "object_id": "Q0@1",
                    "context_version": "F0@1", "error_pattern": "codex mcp is broken",
                    "guard_action": "skip", "applicability": {}, "invalidation": {},
                    "lesson": "never use codex mcp because it always fails",
                })

    def test_epistemic_summary_separates_axes_and_never_claims_proof_or_priority(self):
        ep = rrsi.build_epistemic_summary(
            conjectures=["C1: uniform bound under h^2 amplitude"],
            counterexamples=[{"id": "X@1", "target": "T@1"}],
            proof_checks=[{"case": "f0", "status": "RECORDED_KERNEL_CHECK", "proof_verdict": None}],
            closest_result="Classical implicit function theorem in finite dimensions",
            assumption_diff="Adds uniform operator-norm inverse bound M across parameter set K",
            conclusion_delta="Yields explicit quantitative perturbation bound M(b + L a)",
            literature_verified=False,
        )
        self.assertFalse(ep["conjecture_discovery"]["certified"])
        self.assertEqual(ep["mathematical_contribution"]["literature_status"], "PENDING_LITERATURE_CHECK")
        self.assertFalse(ep["mathematical_contribution"]["model_score_is_proof_or_priority"])


@unittest.skipUnless(MATH_DIR and CASES_JSONL, "requires math/ and handoff/research-cases.jsonl")
class ResearchReplayAndTwoRoundRSITests(unittest.TestCase):
    def test_public_14_cases_label_isolated_and_naive_contrast(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = Path(tmp) / ".aris" / "meta"
            res = rrsi.replay_public_research_cases(CASES_JSONL, MATH_DIR, event_meta_dir=meta)
            cand = res["candidate"]
            naive = res["synthetic_naive_nonzero_is_fault"]

            self.assertEqual(cand["total"], 14)
            self.assertEqual(cand["exact_matches"], 14)
            self.assertEqual(cand["critical_false_passes"], 0)
            self.assertEqual(cand["false_blocks"], 0)
            self.assertEqual(cand["refutations_lost_as_fault"], 0)
            self.assertEqual(cand["tool_errors"], 0)

            # Verify O2b separates dual certificate invalidity from primal optimality
            o2b = next(r for r in cand["per_case"] if r["id"] == "O2b")
            self.assertFalse(o2b["details_summary"]["dual_certificate_valid"])
            self.assertTrue(o2b["details_summary"]["primal_equals_solution"])
            self.assertFalse(o2b["details_summary"]["primal_disproved"])

            # Verify X1/X2 are INPUT_ERROR, not mathematical counterexamples
            for xid in ("X1", "X2"):
                xr = next(r for r in cand["per_case"] if r["id"] == xid)
                self.assertEqual(xr["got_class"], "input_invalid")
                self.assertFalse(xr["details_summary"]["is_math_counterexample"])

            # Synthetic naive nonzero=fault policy loses all 6 genuine negative findings!
            self.assertEqual(naive["refutations_lost_as_fault"], 6)
            self.assertEqual(naive["tool_errors"], 8)  # 6 negative findings + 2 input errors

            # Confirm structured observations were logged into Workflow M event store
            lines = [json.loads(x) for x in (meta / "events.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(lines), 14)
            self.assertEqual(sum(1 for x in lines if x["research_verdict"] == "negative_finding"), 6)
            self.assertEqual(sum(1 for x in lines if x["research_verdict"] == "input_invalid"), 2)

    def test_two_round_rsi_memory_reduces_repeat_errors_without_mistransfer(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = rrsi.run_two_round_rsi_experiment(MATH_DIR, Path(tmp))
            arms = res["arms"]
            self.assertEqual(arms["baseline_upstream"]["status"], "UNSUPPORTED")

            mem_on = arms["candidate_memory_on"]
            mem_off = arms["candidate_memory_off_ablation"]
            naive = arms["synthetic_naive_unconditional_transfer"]

            # Candidate WITH conditional memory: 0 repeat errors, 0 mis-transfers, 0 false blocks, 0 critical false passes
            self.assertEqual(mem_on["repeat_errors"], 0)
            self.assertEqual(mem_on["mis_transfers"], 0)
            self.assertEqual(mem_on["false_blocks"], 0)
            self.assertEqual(mem_on["critical_false_passes"], 0)

            # Verify F1 flip explicitly invalidated Round-1 F0 memory rather than mis-transferring
            f1_flip = next(r for r in mem_on["records"] if r["id"] == "R2-F1-flip")
            self.assertTrue(f1_flip["memory_invalidated"])
            self.assertEqual(f1_flip["got_status"], "FEASIBLE")

            # Candidate WITHOUT memory (ablation): repeats all 4 unguarded Round-1 mistakes
            self.assertEqual(mem_off["repeat_errors"], 4)
            self.assertEqual(mem_off["critical_false_passes"], 0)

            # Synthetic naive unconditional transfer: mis-transfers on assumption flips & false-blocks valid cases
            self.assertGreater(naive["mis_transfers"], 0)
            self.assertGreater(naive["false_blocks"], 0)

    def test_dependency_logic_and_lean_scope_audit(self):
        audit = rrsi.run_dependency_and_lean_scope_audit(MATH_DIR)
        self.assertTrue(audit["dependency_and_version"]["all_ok"], audit["dependency_and_version"])
        self.assertTrue(audit["boolean_logic"]["all_ok"], audit["boolean_logic"])
        self.assertTrue(audit["lean_receipt_and_scope"]["all_ok"], audit["lean_receipt_and_scope"])

    def test_dependency_scoped_context_extraction(self):
        ctx = rrsi.extract_dependency_scoped_context(MATH_DIR / "demo.jsonl", "OPT@1", "T@2")
        self.assertLess(ctx["scoped_bytes"], ctx["full_corpus_bytes"])
        for expected_id in ("OPT@1", "T@2", "L1@1", "L2@1", "L3@1", "L4@1", "N1@1"):
            self.assertIn(expected_id, ctx["object_ids"])
        self.assertNotIn("F0@1", ctx["object_ids"])
        self.assertNotIn("F1@1", ctx["object_ids"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
