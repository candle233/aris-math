import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from memory import build, connect, get, impact, nbytes, pack, packet, search
from logic import possible

P, Q, R = (["atom", s] for s in "PQR")
DATA = Path(__file__).with_name("demo.jsonl").read_text(encoding="utf-8")


class LogicTests(unittest.TestCase):
    def test_not_of_unknown_is_not_true(self):
        self.assertEqual(possible(["not",P],{})["possible"],[False,True])
        self.assertEqual(possible(["not",P],{"P":False})["possible"],[True])

    def test_correct_binary_truth_tables(self):
        for op, expected in [("and","0001"),("or","0111"),("xor","0110"),
                             ("implies","1101"),("iff","1001")]:
            got = [int(possible([op,P,Q],{"P":a,"Q":b})["possible"][0])
                   for a in (False,True) for b in (False,True)]
            self.assertEqual(got,list(map(int,expected)))

    def test_xor_needs_both_sides_or_a_rule(self):
        self.assertEqual(possible(["xor",P,Q],{"P":True})["possible"],[False,True])
        self.assertEqual(possible(["xor",P,P],{})["possible"],[False])

    def test_parity_vs_exactly_one(self):
        env = {k:True for k in "PQR"}
        self.assertEqual(possible(["parity",P,Q,R],env)["possible"],[True])
        self.assertEqual(possible(["exactly_one",P,Q,R],env)["possible"],[False])
        with self.assertRaises(ValueError): possible(["xor",P,Q,R],env)

    def test_out_of_fragment_and_conflict(self):
        with self.assertRaises(ValueError): possible(["forall","x",P],{})
        with self.assertRaises(ValueError): possible(P,{"P":"CONFLICT"})
        with self.assertRaises(ValueError): possible(["or",*[["atom",str(i)] for i in range(13)]],{})


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.source=Path(self.tmp.name)/"source.jsonl"
        self.db=Path(self.tmp.name)/"demo.sqlite"
        self.source.write_text(DATA,encoding="utf-8")
        build(self.source,self.db)
        self.c=connect(self.db)
        self.addCleanup(self.c.close)

    def test_branch_refutation_not_goal_refutation(self):
        p=packet(self.c,"OPT@1","T@2")
        self.assertEqual([r["state"] for r in p["routes"]],["NEEDS_WORK","NEEDS_WORK","UNUSABLE"])
        self.assertEqual(p["goal"]["ledger"],"OPEN")
        self.assertIsNone(p["proof_verdict"])
        self.assertEqual(p["premises"]["L2@1"]["ledger"],"OPEN")
        self.assertEqual(len(p["premises"]),4)
        self.assertEqual(p["memories"][0]["id"],"N1@1")

    def test_conflict(self):
        self.assertEqual(packet(self.c,"LOG@1","Z@1")["goal"]["ledger"],"CONFLICT")

    def test_conflicting_financial_models_do_not_leak(self):
        for i,status in enumerate(["REFUTED","SUPPORTED"]):
            ctx=f"F{i}@1"
            self.assertEqual(packet(self.c,ctx,f"Q{i}@1")["goal"]["ledger"],status)
            self.assertEqual(len(search(self.c,ctx,"可测")["matches"]),1)
            with self.assertRaises(ValueError):get(self.c,ctx,f"Q{1-i}@1")

    def test_ancestry_not_logical_dependency(self):
        self.assertEqual(impact(self.c,"OPT@1","T@1")["review_candidates"],[])
        self.assertEqual(impact(self.c,"OPT@1","L1@1")["review_candidates"],["C@1","T@2"])

    def test_text_and_short_alias(self):
        self.assertEqual(search(self.c,"OPT@1","梯度")["matches"][0]["id"],"T@2")
        self.assertEqual(search(self.c,"OPT@1","一致收敛")["matches"][0]["id"],"T@1")

    def test_budget_failure(self):
        p=packet(self.c,"OPT@1","T@2",200)
        self.assertFalse(p["complete_one_hop"])
        self.assertEqual(p["reason"],"BUDGET_EXCEEDED")
        self.assertLessEqual(nbytes(p),200)

    def test_invalid_snapshot_keeps_prior_index(self):
        bad = {"kind":"route","name":"bad","ctx":"OPT@1","id":"BAD@1",
               "head":"T@2","needs":["Q1@1"]}
        self.source.write_text(DATA+pack(bad)+"\n",encoding="utf-8")
        with self.assertRaises(ValueError): build(self.source,self.db)
        self.source.write_text(DATA+DATA,encoding="utf-8")
        with self.assertRaises(sqlite3.IntegrityError): build(self.source,self.db)
        c=connect(self.db)
        self.addCleanup(c.close)
        self.assertEqual(get(c,"OPT@1","T@2")["id"],"T@2")

    def test_two_true_routes_never_imply_exclusivity(self):
        rows=[json.loads(x) for x in DATA.splitlines()]
        for row in rows:
            if row["id"]=="E2@1":row["stage"]="reviewed"
        rows.append({"id":"E3@1","ctx":"OPT@1","kind":"evidence","target":"L3@1",
                     "sign":"+","stage":"reviewed","name":"synthetic","detail":"fixture only"})
        self.source.write_text("".join(pack(r)+"\n" for r in rows),encoding="utf-8")
        other=self.db.with_name("other.sqlite")
        build(self.source,other)
        c=connect(other)
        self.addCleanup(c.close)
        p=packet(c,"OPT@1","T@2")
        self.assertEqual([r["state"] for r in p["routes"]].count("CHECK_RULE"),2)
        self.assertEqual(p["goal"]["ledger"],"OPEN")
        self.assertIsNone(p["proof_verdict"])


if __name__=="__main__":
    unittest.main()
