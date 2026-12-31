"""Bind only the exact two previously reviewed encodings to the ARIS demonstration packet."""
import argparse
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import sys

import memory

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT/"plugins/aris-finance/scripts"))
import finance

# Hand-authored input -> demonstration case. Changing JSON IDs alone never grants a match.
BINDINGS = {
    "f2128c974383b7318ad6e463cf6522fad33e313867cf6a10b15de4f6a8ed0cf0": ("f0","F0@1","Q0@1","INFEASIBLE"),
    "64defa07e1f57d92908cb53206fe7fa61203af37f52cbd9dbecf64524f5af2bf": ("f1","F1@1","Q1@1","FEASIBLE"),
}


def packet(db, data, report=None):
    result = finance.check(data,"admissibility")
    info = {"finance": result, "proof_verdict": None, "writeback": False}
    pin = BINDINGS.get(result["input_sha256"])
    if not pin:
        return dict(info,status="UNBOUND_INPUT")
    case,ctx,goal,status = pin
    if (ctx,goal,status) != (result["context"],result["goal"],result["status"]):
        return dict(info,status="BINDING_CONFLICT")
    with closing(memory.connect(db)) as c:
        ref = memory.packet(c,ctx,goal,lean_report=report or ROOT/f"reports/{case}.json")
    evidence = ref.get("lean",{})
    if (evidence.get("case")!=case or evidence.get("status")!="RECORDED_KERNEL_CHECK" or
            evidence.get("polarity")!=("-" if status=="INFEASIBLE" else "+")):
        return dict(info,status="STALE_OR_INVALID")
    return dict(info,status="HISTORICAL_REFERENCE",research=ref,
                lean_scope="Only q=X observability and position bounds. Cash, expected returns, "
                           "arbitrage and equilibrium are outside the Lean statement.")


def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("db",type=Path)
    a.add_argument("file",type=Path)
    a.add_argument("--report",type=Path)
    args=a.parse_args()
    try:
        x = packet(args.db,finance.load(args.file),args.report)
    except (OSError,TypeError,ValueError,KeyError,RecursionError,sqlite3.Error) as err:
        print(json.dumps({"status":"INPUT_ERROR","reason":str(err),"proof_verdict":None},ensure_ascii=False))
        return 2
    print(json.dumps(x,ensure_ascii=False,indent=2,default=str))
    return 0 if x["status"]=="HISTORICAL_REFERENCE" else 1


if __name__=="__main__":
    raise SystemExit(main())
