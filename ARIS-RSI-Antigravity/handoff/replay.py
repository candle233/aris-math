#!/usr/bin/env python3
"""Recompute the public finance / optimization CLI examples, without running any agent."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES = [
    ("F1a","finance","admissibility","f0",1,"INFEASIBLE"),
    ("F1b","finance","admissibility","f1",0,"FEASIBLE"),
    ("F2a","finance","equilibrium","market",0,"EQUILIBRIUM_CANDIDATE_MATCH"),
    ("F2b","finance","equilibrium","market-wrong",1,"EQUILIBRIUM_MISMATCH"),
    ("F3a","finance","empirical","events",0,"TIMELINE_CHECKED"),
    ("F3b","finance","empirical","events-leak",1,"TIMELINE_BLOCKED"),
    ("O1a","optimization","kkt","interior",0,"KKT_MATCH"),
    ("O1b","optimization","kkt","nonoptimal",1,"KKT_MISMATCH"),
    ("O2a","optimization","duality","interior",0,"ZERO_GAP"),
    ("O2b","optimization","duality","wrong-price",1,"POSITIVE_GAP"),
    ("O3a","optimization","sensitivity","interior",0,"PARAMETER_DERIVATIVE"),
    ("O3b","optimization","sensitivity","kink",1,"NONDIFFERENTIABLE"),
    ("X1","finance","empirical","f0",2,"INPUT_ERROR"),
    ("X2","optimization","discretization","interior",2,"INPUT_ERROR"),
]


def main():
    bad = []
    with tempfile.TemporaryDirectory(prefix="research-cli-") as tmp:
        env = dict(HOME=tmp, USERPROFILE=tmp, TMPDIR=tmp, PYTHONUTF8="1", PYTHONNOUSERSITE="1",
                   PATH=os.defpath, PYTHONDONTWRITEBYTECODE="1")
        for key, domain, action, example, code, status in CASES:
            base = "plugins/aris-" + domain
            tool = "finance" if domain == "finance" else "optimize"
            args = [f"{base}/scripts/{tool}.py", action, f"{base}/examples/{example}.json"]
            p = subprocess.run([sys.executable, *args], cwd=ROOT/"math", env=env, timeout=20,
                               capture_output=True, encoding="utf-8")
            try:
                data = json.loads(p.stdout)
            except ValueError:
                data = {}
            matched = (isinstance(data,dict) and code==p.returncode and status==data.get("status")
                       and "proof_verdict" in data and data["proof_verdict"] is None)
            if not matched:
                bad.append(key)
            label = {0:"check_completed",1:"negative_finding",2:"input_invalid"}[code]
            row = dict(id=key, origin="public_cli_example", cwd="math", args=args, expected_class=label,
                       expected_status=status, expected_exit=code, actual_exit=p.returncode, matched=matched)
            if isinstance(data,dict):
                for k in ("context","goal","status","proof_verdict"):
                    if k in data:
                        row[k] = data[k]
            print(json.dumps(row,ensure_ascii=False))
    print(f"{len(CASES)-len(bad)}/{len(CASES)} CLI results matched. Mismatches: {bad}",file=sys.stderr)
    return int(bool(bad))

if __name__ == "__main__":
    sys.exit(main())
