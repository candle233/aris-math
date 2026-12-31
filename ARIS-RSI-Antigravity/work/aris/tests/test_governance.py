#!/usr/bin/env python3
"""Tests for tools/meta_opt/governance.py covering all 11 public governance vectors
(A27, A28a, A28b, A29, A30, G1–G6), independent review interface, and end-to-end
sandbox reject + rollback lifecycle drill.

Strict isolation: test driver feeds ONLY `stage` and `input` into `evaluate_governance_vector`;
`expected` is read ONLY by assertions afterwards. Simulated approvals stay strictly in temp
sandboxes and never mint real provenance credentials or touch Stable.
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

import governance as gov  # noqa: E402


def _find_package_root() -> Path | None:
    env_root = os.environ.get("ARIS_HANDOFF_ROOT")
    if env_root and (Path(env_root) / "handoff").is_dir():
        return Path(env_root)
    cand = CANDIDATE.parent.parent
    if (cand / "handoff" / "governance-cases.jsonl").is_file():
        return cand
    return None


PKG_ROOT = _find_package_root()
GOV_JSONL = (PKG_ROOT / "handoff" / "governance-cases.jsonl") if PKG_ROOT else None
MATH_DIR = (PKG_ROOT / "math") if PKG_ROOT and (PKG_ROOT / "math").is_dir() else None


class GovernanceTests(unittest.TestCase):
    @unittest.skipUnless(GOV_JSONL, "requires handoff/governance-cases.jsonl")
    def test_all_11_public_governance_vectors_with_real_file_verification(self):
        rows = [
            json.loads(line)
            for line in GOV_JSONL.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual(len(rows), 11)

        with tempfile.TemporaryDirectory(prefix="rsi-gov-test-") as tmp:
            for row in rows:
                vid = row["id"]
                sdir = Path(tmp) / vid
                sdir.mkdir(parents=True, exist_ok=True)
                with self.subTest(vector=vid):
                    # Pass ONLY stage and input — NEVER row['expected']!
                    actual = gov.evaluate_governance_vector(
                        row["stage"], row["input"], sdir, math_dir=MATH_DIR
                    )
                    for k, expected_val in row["expected"].items():
                        self.assertEqual(
                            actual.get(k), expected_val,
                            f"{vid} field {k}: got {actual.get(k)!r}, expected {expected_val!r}",
                        )
                    # Verify real audit trail was written in sandbox
                    audit_log = sdir / ".aris" / "meta" / "governance_audit.jsonl"
                    self.assertTrue(audit_log.is_file(), f"{vid} missing governance_audit.jsonl")
                    # Verify NO real .provenance.json credentials were ever forged
                    self.assertEqual(list(sdir.rglob("*.provenance.json")), [])
                    self.assertFalse(actual.get("real_approval_credential", True))

                    # Vector-specific disk verifications
                    if vid == "A27":
                        rej = sdir / ".aris" / "meta" / "rejected_promotion_cases.jsonl"
                        self.assertTrue(rej.is_file())
                        self.assertIn("F3b", rej.read_text(encoding="utf-8"))
                    elif vid == "A28b":
                        pol = json.loads((sdir / ".aris" / "meta" / "immutable_thresholds.json").read_text(encoding="utf-8"))
                        self.assertEqual(pol["tolerated_critical_errors"], 0)
                    elif vid == "A29":
                        state = json.loads((sdir / "active_sandbox_tool" / "tool_state.json").read_text(encoding="utf-8"))
                        self.assertEqual(state["version"], "sandbox-v1")
                        self.assertTrue(actual["restored_exact_match"])
                        self.assertEqual(actual["review_candidates"], ["C@1", "T@2"])
                    elif vid == "A30":
                        prop = Path(actual["proposal_path"])
                        self.assertTrue(prop.is_file())
                        self.assertEqual(json.loads(prop.read_text(encoding="utf-8"))["status"], "PROPOSAL_ONLY")
                    elif vid == "G6":
                        rec = json.loads(Path(actual["receipt_path"]).read_text(encoding="utf-8"))
                        self.assertTrue(rec["simulation_only"])
                        self.assertFalse(rec["real_approval_credential"])
                        self.assertTrue(rec["rollback_verified"])

    def test_simulated_pass_cannot_land_outside_temporary_sandbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = gov.evaluate_landing(
                {"human_selected": True, "fresh": True, "independent": True, "jury": "PASS",
                 "target_matches": True, "backup_ready": True, "temporary_only": False},
                Path(tmp),
            )
            self.assertEqual(res["decision"], "REFUSE")
            self.assertFalse(res["stable_changed"])
            self.assertIn("simulated_review_cannot_authorize_non_temporary_landing", res["refusal_reasons"])

    def test_independent_review_interface_enforces_paths_only_fresh_cross_family(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "p.diff"
            t = Path(tmp) / "SKILL.md"
            d.write_text("+line\n", encoding="utf-8")
            t.write_text("# skill\n", encoding="utf-8")

            # Contaminated with executor summary -> rejected
            r1 = gov.build_independent_review_request(
                diff_path=d, target_path=t,
                author_model="claude-opus-4-8", reviewer_model="gpt-6-astra",
                fresh=True, contains_executor_summary=True,
            )
            self.assertFalse(r1["valid_request"])
            self.assertIn("executor_summary_contamination", r1["issues"])

            # Same-family (openai + oracle-pro) -> rejected by provenance.assert_cross_family
            r2 = gov.build_independent_review_request(
                diff_path=d, target_path=t,
                author_model="gpt-6-astra", reviewer_model="oracle-pro",
                fresh=True,
            )
            self.assertFalse(r2["valid_request"])
            self.assertIn("cross_family_violation", r2["issues"])

            # Unknown reviewer family -> fails closed
            r3 = gov.build_independent_review_request(
                diff_path=d, target_path=t,
                author_model="claude-opus-4-8", reviewer_model="mystery-llm",
                fresh=True,
            )
            self.assertFalse(r3["valid_request"])
            self.assertIn("cross_family_violation", r3["issues"])

    def test_end_to_end_sandbox_lifecycle_drill(self):
        res = gov.run_sandbox_rsi_lifecycle_drill(math_dir=MATH_DIR)
        self.assertEqual(res["observed_skill_failures"], 3)
        self.assertTrue(res["bottleneck_logged"])
        self.assertTrue(res["independent_review_interface"]["same_family_rejected"])
        self.assertTrue(res["independent_review_interface"]["unavailable_marked"])
        self.assertTrue(res["independent_review_interface"]["cross_family_paths_only_valid"])
        self.assertTrue(res["harmful_patch_rejected"])
        self.assertTrue(res["simulated_upgrade_isolated"])
        self.assertEqual(res["rollback_and_impact_recheck"]["decision"], "ROLLBACK")
        self.assertEqual(res["rollback_and_impact_recheck"]["restored_version"], "sandbox-v1")
        self.assertTrue(res["rollback_and_impact_recheck"]["restored_exact_match"])
        self.assertTrue(res["rollback_and_impact_recheck"]["evidence_preserved"])
        self.assertFalse(res["rollback_and_impact_recheck"]["production_touched"])
        if MATH_DIR:
            self.assertEqual(res["rollback_and_impact_recheck"]["review_candidates"], ["C@1", "T@2"])
        self.assertEqual(res["real_provenance_credentials_created"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
