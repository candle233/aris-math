"""Use ARIS_REQUIRE_FULL=1 to require the pinned Lean toolchain and Mathlib."""
from contextlib import closing
from pathlib import Path
import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

import lean_bridge as b
import lean_logic
import memory

FULL = os.getenv("ARIS_REQUIRE_FULL") == "1"
RUN_CORE = FULL or shutil.which("lean") is not None
RUN_MATH = FULL or (RUN_CORE and (os.getenv("ARIS_MATHLIB") or
                      (b.ROOT/"mathlib-env/.lake/packages/mathlib").is_dir()))
P, Q, R = [["atom", n] for n in "PQR"]


class TestBinding(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.db = self.tmp/"index.sqlite"
        memory.build(b.ROOT/"demo.jsonl", self.db)

    def test_no_tool(self):
        r = b.verify(self.db, "f0", lean=str(self.tmp/"absent"))
        self.assertEqual(r["status"], "UNAVAILABLE")
        self.assertIsNone(r["proof_verdict"])

    def test_invalid_scope(self):
        self.assertEqual(b.verify(self.db, "../../f0")["status"], "STALE")
        with self.assertRaises(ValueError):
            b.write_json(self.tmp/"test.sqlite", {})

    def test_changed_record(self):
        for field, key in (("assumptions", "F0@1"), ("statement", "Q0@1")):
            rows = [json.loads(line) for line in (b.ROOT/"demo.jsonl").read_text(
                encoding="utf-8").splitlines()]
            for row in rows:
                if row["id"] == key:
                    row[field] = ["different"] if field == "assumptions" else "different"
            modified = self.tmp/"changed.jsonl"
            modified.write_text("".join(memory.pack(o)+"\n" for o in rows), encoding="utf-8")
            memory.build(modified, self.db)
            self.assertEqual(b.verify(self.db, "f0")["status"], "STALE")
            with closing(memory.connect(self.db)) as c:
                self.assertEqual(b.reference(c,"F0@1","Q0@1",b.ROOT/"reports/f0.json")["status"],
                                 "STALE_OR_INVALID")

    def test_init_and_changed_spec(self):
        shutil.copytree(b.FORMAL/"f0", self.tmp/"new", ignore=shutil.ignore_patterns("case.json"))
        with patch.object(b, "FORMAL", self.tmp):
            args = (self.db, "new", "F0@1", "Q0@1", "core", "refutation", "two states")
            b.init_case(*args)
            with self.assertRaises(FileExistsError):
                b.init_case(*args)
            with closing(memory.connect(self.db)) as c:
                self.assertEqual(b.binding(c, "new")[0]["polarity"], "-")
            (self.tmp/"new/Spec.lean").write_text("def ArisSpec.target : Prop := True\n",encoding="utf-8")
            self.assertEqual(b.verify(self.db, "new")["status"], "STALE")

    def test_receipt_scope_and_ledger(self):
        with closing(memory.connect(self.db)) as c:
            before = c.total_changes
            for key in b.CASES:
                path = b.ROOT/f"reports/{key}.json"
                record = b.read_json(b.FORMAL/key/"case.json")
                result = memory.packet(c,record["ctx"],record["goal"],lean_report=path)
                self.assertEqual(result["lean"]["status"], "RECORDED_KERNEL_CHECK", key)
                self.assertTrue(result["lean"]["unsigned"])
                self.assertIsNone(result["proof_verdict"])
                self.assertFalse(result["lean"]["proof_verdict"])
                if key == "xor":
                    self.assertEqual(result["goal"]["ledger"], "CONFLICT")
                    self.assertIsNone(result["lean"]["polarity"])
                if key == "t2":
                    self.assertEqual(result["goal"]["ledger"], "OPEN")
                if key == "t1":
                    self.assertEqual(result["lean"]["relation"], "witness")
            x = memory.packet(c,"OPT@1","T@2",lean_report=b.ROOT/"reports/t1.json")
            self.assertEqual(x["lean"]["status"], "STALE_OR_INVALID")
            self.assertEqual(c.total_changes, before)

    def test_reject_malformed_or_modified_receipts(self):
        with closing(memory.connect(self.db)) as c:
            for name, value in (("proof_sha256","0"),("human_approval",True),
                    ("policy",["sorryAx"]),("steps",[]),("status","PROOF_FAILED"),
                    ("audit",None),("binding",{}),("bridge_sha256",None)):
                obj = b.read_json(b.ROOT/"reports/f0.json")
                obj[name] = value
                f = self.tmp/(name+".json")
                b.write_json(f, obj)
                self.assertEqual(b.reference(c,"F0@1","Q0@1",f)["status"], "STALE_OR_INVALID")

    def test_translator_scope(self):
        strange = ["atom", "P\naxiom fake : False"]
        env, _, source, proof = lean_logic.translate(["implies", strange, strange])
        self.assertEqual(list(env.values()), ["p0"])
        self.assertNotIn("fake", source+proof)
        with self.assertRaises(ValueError):
            lean_logic.translate(["forall",P])
        with self.assertRaises(ValueError):
            lean_logic.translate(["and", *[["atom",str(i)] for i in range(7)]])

    @unittest.skipUnless(RUN_CORE, "requires Lean")
    def test_core_proofs(self):
        for case in ("f0","f1","xor"):
            self.check_proof(case)

    def check_proof(self, case):
        r = b.verify(self.db, case)
        self.assertEqual(r["status"], "KERNEL_CHECKED", str(r)[-1400:])
        self.assertTrue(r["audit"]["matches"])
        self.assertFalse(r["unapproved_axioms"])
        self.assertEqual(r["semantic_review"], "PENDING")
        self.assertIsNone(r["human_approval"])
        self.assertIsNone(r["proof_verdict"])
        self.assertEqual([s["exit"] for s in r["steps"]], [0]*5)

    @unittest.skipUnless(RUN_CORE, "requires Lean")
    def test_rejections(self):
        for name, code in (("wrong","PROOF_FAILED"), ("changed","TYPE_MISMATCH"),
                           ("other","TYPE_MISMATCH"),("indirect","AXIOMS_REJECTED"),
                           ("sorry","SORRY_REJECTED"), ("missing","AUDIT_FAILED")):
            with self.subTest(candidate=name):
                r = b.verify(self.db,"f0",b.FORMAL/f"negative/{name}.lean")
                self.assertEqual(r["status"],code)
                self.assertIsNone(r["proof_verdict"])
                if name == "indirect":
                    self.assertIn("shortcut", r["unapproved_axioms"])
                if name == "sorry":
                    self.assertIn("sorryAx", r["unapproved_axioms"])

    @unittest.skipUnless(RUN_CORE, "requires Lean")
    def test_search(self):
        neg = b.FORMAL/"negative/wrong.lean"
        pos = b.FORMAL/"f0/Proof.lean"
        r = b.search(self.db, "f0", [neg, pos, neg])
        self.assertEqual((r["status"],r["selected"],len(r["trials"])),("ROUTE_FOUND",1,2))
        self.assertIsNone(r["proof_verdict"])
        self.assertEqual(b.search(self.db,"f0",[neg])["status"],"NO_VERIFIED_ROUTE")

    @unittest.skipUnless(RUN_CORE, "requires Lean")
    def test_lean_propositional_classification(self):
        for expr, kind in ((["or",P,["not",P]],"TAUTOLOGY"),
                (["and",P,["not",P]],"CONTRADICTION"),
                (["xor",P,Q],"CONTINGENT"),
                (["implies",["exactly_one",P,Q,R],["parity",P,Q,R]],"TAUTOLOGY"),
                (["iff",["exactly_one",P,Q,R],["parity",P,Q,R]],"CONTINGENT")):
            with self.subTest(expr=expr):
                r = lean_logic.prove(expr)
                self.assertEqual(r["status"],"KERNEL_CHECKED",str(r)[-1200:])
                self.assertEqual(r["checked_class"],kind)

    @unittest.skipUnless(RUN_MATH, "requires Lean and prepared Mathlib")
    def test_mathlib_proofs(self):
        for case in ("t1","t2","operator"):
            with self.subTest(case=case):
                self.check_proof(case)

    @unittest.skipUnless(RUN_MATH, "requires Lean and prepared Mathlib")
    def test_mathlib_symbol_lookup(self):
        r = b.verify(self.db,"t2",lookup=["Real.hasDerivAt_sin","csSup_le"])
        self.assertEqual(r["status"],"LOOKUP_ONLY")
        self.assertIn("Real.hasDerivAt_sin",r["steps"][-1]["stdout"])
        self.assertIsNone(r["proof_verdict"])


if __name__ == "__main__":
    unittest.main()
