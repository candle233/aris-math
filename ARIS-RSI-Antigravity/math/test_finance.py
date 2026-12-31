"""Offline finance regression, integration and portability tests."""
from fractions import Fraction as F
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import sys
import unittest

import memory
from finance_packet import finance as mf, packet

ROOT = Path(__file__).resolve().parent
PLUGIN = ROOT / "plugins/aris-finance"


def fixture(name):
    return mf.load(PLUGIN / "examples" / (name+".json"))


class FinanceTests(unittest.TestCase):
    def test_manifest_and_router(self):
        expected = {"mf-model","mf-stochastic","mf-admissibility","mf-equilibrium",
                    "mf-counterexample","mf-empirical"}
        self.assertEqual({p.parent.name for p in PLUGIN.glob("skills/*/SKILL.md")},expected)
        for name in expected:
            text = (PLUGIN/"skills"/name/"SKILL.md").read_text(encoding="utf-8")
            self.assertIn("name: "+name+"\n",text)
            self.assertIn("finance.py\" "+name[3:]+" ",text)
        for name in (".claude-plugin/plugin.json",".codex-plugin/plugin.json","plugin.json"):
            self.assertEqual(mf.load(PLUGIN/name)["name"], "aris-finance")
        for name in (".agents/plugins/marketplace.json",".claude-plugin/marketplace.json"):
            src = mf.load(ROOT/name)["plugins"][0]["source"]
            self.assertEqual(ROOT / (src["path"] if isinstance(src,dict) else src), PLUGIN)

    def test_example_actions_cli(self):
        for action,name,status,code in (
            ("model","f0","MODEL_PARSED",0),("stochastic","f0","CONDITIONAL_MEANS_COMPUTED",0),
            ("admissibility","f0","INFEASIBLE",1),("admissibility","f1","FEASIBLE",0),
            ("counterexample","f1","ARBITRAGE_WITNESS",1),
            ("equilibrium","market","EQUILIBRIUM_CANDIDATE_MATCH",0),
            ("equilibrium","market-wrong","EQUILIBRIUM_MISMATCH",1),
            ("empirical","events","TIMELINE_CHECKED",0),
            ("empirical","events-leak","TIMELINE_BLOCKED",1),("empirical","f0","INPUT_ERROR",2)):
            with self.subTest(action=action,name=name):
                p = subprocess.run([sys.executable,str(PLUGIN/"scripts/finance.py"),action,
                                    str(PLUGIN/"examples"/(name+".json"))],
                                   cwd=ROOT,capture_output=True,encoding="utf-8")
                self.assertEqual(p.returncode,code,p.stderr)
                r=json.loads(p.stdout)
                self.assertEqual(r["status"],status)
                self.assertIsNone(r["proof_verdict"])

    def test_reject_malformed(self):
        for v in (True,0.5,"nan","1/0","",False):
            with self.assertRaises(ValueError): mf.num(v)
        d=fixture("f0")
        d["states"][0]["p"]="1/3"
        with self.assertRaises(ValueError): mf.check(d,"model")
        d=fixture("f0")
        d["interest_rate"]=1
        with self.assertRaises(ValueError): mf.check(d,"admissibility")
        with self.assertRaises(ValueError): mf.unique([("price",1),("price",2)])

    def test_information_and_conditional_means(self):
        for m,drift in (("f0",[0]),("f1",[1,-1])):
            r=mf.check(fixture(m),"stochastic")["details"]
            self.assertEqual([c["drift"] for c in r["cells"]],drift)
            self.assertEqual(r["price_martingale_under_P"],m=="f0")
            self.assertEqual(r["measure"],"P")

    def test_strategy_vs_raw_profit(self):
        hidden=mf.check(fixture("f0"),"admissibility")["details"]
        self.assertEqual(hidden["arithmetic_mean"],1)
        self.assertIsNone(hidden["admissible_expected_pnl"])
        self.assertIn(["HOLDING_NOT_OBSERVABLE","same"],hidden["violations"])
        visible=mf.check(fixture("f1"),"admissibility")["details"]
        self.assertEqual(visible["admissible_expected_pnl"],1)

    def test_constant_position(self):
        d=fixture("f0")
        for x in d["states"]: x.update(holding="1/2",cash="-1/2")
        self.assertEqual(mf.check(d,"admissibility")["details"]["admissible_expected_pnl"],0)

    def test_constraints_independent(self):
        d=fixture("f1")
        d.update(entry_fee="1/10",limit="1/2")
        violations=mf.check(d,"admissibility")["details"]["violations"]
        self.assertIn(["INITIAL_BUDGET","up"],violations)
        self.assertIn(["POSITION_LIMIT","up"],violations)
        d.update(limit=1)
        d["states"][0]["cash"]="-11/10"
        d["states"][1]["cash"]="9/10"
        self.assertEqual(mf.check(d,"admissibility")["details"]["admissible_expected_pnl"],F(9,10))

    def test_witness_in_one_model_only(self):
        self.assertEqual(mf.check(fixture("f0"),"counterexample")["status"],"NO_WITNESS_FOUND")
        d=fixture("f1")
        r=mf.check(d,"counterexample")
        self.assertEqual(r["status"],"ARBITRAGE_WITNESS")
        w=r["details"]
        for x in d["states"]:
            use=x["observation"]==w["nonzero_cell"]
            x.update(holding=str(w["holding"]) if use else 0,cash=str(w["cash"]) if use else 0)
        verify=mf.check(d,"admissibility")
        self.assertEqual(verify["status"],"FEASIBLE")
        self.assertEqual(verify["details"]["terminal_wealth"],w["terminal_wealth"])
        self.assertTrue(min(w["terminal_wealth"].values())>=0 and max(w["terminal_wealth"].values())>0)
        d["entry_fee"]=1
        self.assertEqual(mf.check(d,"counterexample")["status"],"NO_WITNESS_FOUND")

    def test_clearing_is_not_optimality(self):
        r=mf.check(fixture("market-wrong"),"equilibrium")
        self.assertEqual(r["details"]["clearing_residual"],0)
        self.assertEqual(r["details"]["nonoptimal"],["A","B"])
        self.assertEqual(r["status"],"EQUILIBRIUM_MISMATCH")

    def test_optimality_is_not_clearing(self):
        d=fixture("market")
        d["supply"]=2
        r=mf.check(d,"equilibrium")
        self.assertEqual(r["details"]["nonoptimal"],[])
        self.assertEqual(r["details"]["clearing_residual"],-2)
        self.assertEqual(r["status"],"EQUILIBRIUM_MISMATCH")

    def test_cost_after_benchmark(self):
        self.assertEqual(mf.check(fixture("events"),"empirical")["details"]["mean_test_net_excess"],F(1,10000))
        d=fixture("events-leak")
        self.assertIsNone(mf.check(d,"empirical")["details"]["mean_test_net_excess"])

    def test_cutoff_and_horizon(self):
        d=fixture("events")
        d["cutoff"]=d["rows"][0]["end"]
        d["horizon_seconds"]=31
        r=mf.check(d,"empirical")["details"]
        self.assertIn(["A","TRAIN_LABEL_CROSSES_CUTOFF"],r["violations"])
        self.assertIn(["B","HORIZON_MISMATCH"],r["violations"])
        self.assertIsNone(r["mean_test_net_excess"])

    def test_temporal_metadata(self):
        with self.assertRaises(ValueError): mf.instant("2026-01-06T14:30:00")
        d=fixture("events")
        d["rows"][1]["signal"]=d["rows"][1]["fill"]
        self.assertEqual(mf.check(d,"empirical")["status"],"TIMELINE_BLOCKED")

    def test_lean_scoping(self):
        with TemporaryDirectory() as tmp:
            db=Path(tmp)/"derived.sqlite"
            memory.build(ROOT/"demo.jsonl",db)
            old=db.read_bytes()
            for name in ("f0","f1"):
                r=packet(db,fixture(name))
                self.assertEqual(r["status"],"HISTORICAL_REFERENCE")
                self.assertTrue(r["research"]["lean"]["unsigned"])
                self.assertIsNone(r["proof_verdict"])
                self.assertFalse(r["writeback"])
            self.assertEqual(packet(db,fixture("f0"),ROOT/"reports/f1.json")["status"],"STALE_OR_INVALID")
            self.assertEqual(old,db.read_bytes())

    def test_changed_inputs_never_inherit_lean(self):
        d=fixture("f1")
        d["states"][0]["observation"]="down"
        for item in (d,dict(fixture("f0"),entry_fee="1/20"),dict(fixture("f0"),context="F0@2")):
            x=packet("no-db-needed.sqlite",item)
            self.assertEqual(x["status"],"UNBOUND_INPUT")
            self.assertNotIn("research",x)


if __name__=="__main__":
    unittest.main()
