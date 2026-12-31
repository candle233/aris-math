import json
from fractions import Fraction as F
import os
from pathlib import Path
from random import Random
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import joint_research as link
from joint_research import opt
import lean_bridge
import memory

ROOT=Path(__file__).resolve().parent
P=ROOT/"plugins/aris-optimization"
FIN=ROOT/"plugins/aris-finance"


def data(name):
    return opt.load(P/"examples"/(name+".json"))


def detail(name,action):
    return opt.check(data(name),action)["detail"]


class Optimizer(unittest.TestCase):
    def test_plugin_contract(self):
        names={"opt-"+x for x in ("model","kkt","duality","counterexample","sensitivity","discretization")}
        fs=list((P/"skills").glob("*/SKILL.md"))
        self.assertEqual({x.parent.name for x in fs},names)
        for x in fs:
            self.assertIn("name: "+x.parent.name+"\n",x.read_text(encoding="utf-8"))
        for manifest in (P/"plugin.json",P/".claude-plugin/plugin.json",P/".codex-plugin/plugin.json"):
            self.assertEqual(opt.load(manifest)["name"],"aris-optimization")
        for f in (".agents/plugins/marketplace.json",".claude-plugin/marketplace.json"):
            entries=opt.load(ROOT/f)["plugins"]
            self.assertEqual(sorted(x["name"] for x in entries),["aris-finance","aris-optimization"])

    def test_cli(self):
        for a,ex,code,status in (
            ("model","interior",0,"MODEL_SOLVED"),("kkt","interior",0,"KKT_MATCH"),
            ("duality","wrong-price",1,"POSITIVE_GAP"),("kkt","nonoptimal",1,"KKT_MISMATCH"),
            ("sensitivity","kink",1,"NONDIFFERENTIABLE"),("counterexample","kink",1,"KINK_WITNESS"),
            ("discretization","lift",0,"LIFTED_BOUND_CHECKED"),("discretization","interior",2,"INPUT_ERROR")):
            r=subprocess.run([sys.executable,str(P/"scripts/optimize.py"),a,str(P/f"examples/{ex}.json")],
                cwd=ROOT,text=True,capture_output=True)
            self.assertEqual(r.returncode,code,r.stderr)
            report=json.loads(r.stdout)
            self.assertEqual(report["status"],status)
            self.assertIsNone(report["proof_verdict"])

    def test_exact_primal_and_dual(self):
        r=detail("interior","duality")
        self.assertEqual(r["minimum"],F(-1,6))
        self.assertEqual(r["solution"],{"A":F(2,3),"B":F(1,3)})
        self.assertEqual(r["certificate"]["gap"],0)
        self.assertTrue(r["certificate"]["valid"])

    def test_wrong_price_does_not_disprove_primal(self):
        r=detail("wrong-price","kkt")
        self.assertTrue(r["candidate_equals_solution"])
        self.assertFalse(r["certificate"]["valid"])
        self.assertEqual(r["certificate"]["gap"],F(1,12))

    def test_distinguish_infeasible_from_nonoptimal(self):
        r=detail("infeasible","duality")
        self.assertIsNone(r["certificate"]["gap"])
        s=detail("nonoptimal","kkt")
        self.assertEqual(s["certificate"]["gap"],F(1,24))
        self.assertTrue(s["certificate"]["feasible"])
        self.assertFalse(s["candidate_equals_solution"])

    def test_clipped_scalar_reference(self):
        # Independent elimination of the budget equation, including zero-width boxes.
        rng=Random(412)
        for _ in range(200):
            a,c=rng.randint(1,9),rng.randint(1,9)
            b,d=rng.randint(-15,15),rng.randint(-15,15)
            l,k=rng.randint(-5,0),rng.randint(-5,0)
            u,v=rng.randint(0,4),rng.randint(0,4)
            B=rng.randint(l+k,u+v)
            t=max(l,B-v,min(u,B-k,F(b-d+c*B,a+c)))
            terms=[opt.Term("a",*map(F,(a,b,l,u))),opt.Term("b",*map(F,(c,d,k,v)))]
            sol,p=opt.solve(terms,F(B))
            self.assertEqual(sol,[t,B-t])
            self.assertEqual(opt.certificate(terms,F(B),sol,p)["gap"],0)

    def test_no_free_coordinate(self):
        d=data("interior")
        for r in d["terms"]:
            r["lower"]=r["upper"]="1/2"
        d["candidate"]={"A":"1/2","B":"1/2"}
        d["price"]=-200
        r=opt.check(d,"kkt")
        self.assertEqual(r["status"],"KKT_MATCH")
        self.assertEqual(opt.check(d,"sensitivity")["detail"]["derivative"],{"A":0,"B":0})

    def test_invalid_terms(self):
        for k,v in (("a",0),("lower",3),("id","B"),("b",True),("b",0.4)):
            d=data("interior")
            d["terms"][0][k]=v
            with self.assertRaises(ValueError): opt.check(d,"kkt")
        for k,v in (("step",0),("budget",3),("candidate",{"A":1}),("covariance",0)):
            with self.assertRaises(ValueError): opt.check(dict(data("interior"),**{k:v}),"kkt")

    def test_derivatives(self):
        s=detail("interior","sensitivity")
        self.assertEqual(s["derivative"],{"A":F(1,3),"B":F(-1,3)})
        r=detail("kink","sensitivity")
        self.assertIsNone(r["derivative"])
        self.assertEqual(r["left"]["slope"],{"A":F(1,2),"B":F(-1,2)})
        self.assertEqual(r["right"]["slope"],{"A":0,"B":0})
        self.assertEqual(opt.check(data("interior"),"counterexample")["status"],"NO_LOCAL_WITNESS")

    def test_adaptive_step(self):
        d=dict(data("interior"),step=20)
        r=opt.check(d,"sensitivity")["detail"]
        self.assertGreater(r["right"]["halvings"],0)
        self.assertEqual(r["derivative"]["A"],F(1,3))
        d["step"]=10**20
        self.assertEqual(opt.check(d,"sensitivity")["status"],"LOCAL_ANALYSIS_UNRESOLVED")

    def test_variable_space(self):
        r=detail("lift","discretization")
        self.assertEqual(r["Dh"],[[F(3,4)]])
        self.assertEqual((r["error"],r["bound"]),(F(1,4),F(1,2)))
        self.assertIsNone(r["convergence"])

    def test_inverse_amplification(self):
        s=detail("unstable","discretization")
        self.assertEqual((s["residual"],s["inverse_norm"],s["error"]),(F(1,1000),1000,1))

    def test_matrix_dimensions(self):
        for key,v in (("A",[[0]]),("B",[[1,2]]),("D",[[1]]),("I",[[2,3]]),("R",[[1],[0]])):
            with self.assertRaises(ValueError):
                opt.check(dict(data("lift"),**{key:v}),"discretization")
        self.assertEqual(opt.inv([[F(0),F(1)],[F(1),F(0)]]),[[0,1],[1,0]])


class Links(unittest.TestCase):
    def test_mean_variance(self):
        inp=opt.load(ROOT/"examples/portfolio.json")
        h=opt.digest(inp)
        r=link.run("portfolio",inp,"2")
        self.assertEqual((r["shares"],r["cash"]),(F(4,9),F(-4,9)))
        self.assertEqual((r["expected_pnl"],r["pnl_variance"],r["objective"]),(F(1,18),F(1,36),F(1,36)))
        self.assertEqual(r["optimization"]["detail"]["certificate"]["gap"],0)
        self.assertEqual(r["finance"]["status"],"FEASIBLE")
        self.assertEqual(h,opt.digest(inp))
        self.assertNotEqual(r["run_input_sha256"],link.run("portfolio",inp,"3")["run_input_sha256"])

    def test_binding_and_sizing(self):
        d=opt.load(ROOT/"examples/portfolio.json")
        d["limit"]="1/10"
        self.assertEqual(link.run("portfolio",d,"2")["shares"],F(1,10))
        d["price"]=2
        for row in d["states"]: row["terminal"]=str(2*F(row["terminal"]))
        d["limit"]=1
        self.assertEqual(link.run("portfolio",d,"2")["shares"],F(2,9))

    def test_reject_extended_model(self):
        d=opt.load(ROOT/"examples/portfolio.json")
        with self.assertRaises(ValueError): link.run("portfolio",d,"0")
        with self.assertRaises(ValueError): link.run("portfolio",dict(d,entry_fee="1/100"),"2")
        d["states"][0]["observation"]="visible"
        with self.assertRaises(ValueError): link.run("portfolio",d,"2")

    def test_market_and_repaired_candidate(self):
        for example,expected in (("market","ORIGINAL_MATCH"),("market-wrong","ORIGINAL_REJECTED")):
            d=opt.load(FIN/f"examples/{example}.json")
            r=link.run("market",d)
            self.assertEqual(r["status"],expected)
            self.assertEqual(r["recomputed_check"]["status"],"EQUILIBRIUM_CANDIDATE_MATCH")
            self.assertEqual(r["recomputed"]["price"],"10")
            self.assertEqual([x["position"] for x in r["recomputed"]["agents"]],["1","-1"])
            self.assertIsNone(r["price_uniqueness"])

    def test_stale_lemma(self):
        with TemporaryDirectory() as temp:
            db=Path(temp)/"index.sqlite"
            memory.build(ROOT/"demo.jsonl",db)
            before=db.read_bytes()
            for case in ("kkt","lifted"):
                t=link.theorem(db,case)
                self.assertEqual(t["status"],"HISTORICAL_LEMMA")
                self.assertTrue(t["packet"]["lean"]["unsigned"])
                self.assertIsNone(t["packet"]["proof_verdict"])
            x=link.run("kkt",data("interior"),db=db,report=ROOT/"reports/lifted.json")
            self.assertEqual(x["separate_theorem"]["status"],"STALE_OR_INVALID")
            self.assertEqual(db.read_bytes(),before)

    @unittest.skipUnless(os.getenv("ARIS_REQUIRE_FULL")=="1" or os.getenv("ARIS_MATHLIB") or
                         (ROOT/"mathlib-env/.lake/packages/mathlib").is_dir(),"requires Lean/Mathlib")
    def test_fresh_lean_builds(self):
        with TemporaryDirectory() as temp:
            db=Path(temp)/"fresh.sqlite"
            memory.build(ROOT/"demo.jsonl",db)
            for case in ("kkt","lifted"):
                r=lean_bridge.verify(db,case)
                self.assertEqual(r["status"],"KERNEL_CHECKED",str(r)[-1100:])
                self.assertEqual(r["unapproved_axioms"],[])
                self.assertIsNone(r["proof_verdict"])
                self.assertEqual(r["semantic_review"],"PENDING")


if __name__=="__main__":
    unittest.main()
