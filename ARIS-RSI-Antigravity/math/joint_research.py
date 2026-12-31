"""Read-only coordination of the two local ARIS plugins and a theorem reference."""
from contextlib import closing
from pathlib import Path
import argparse
import copy
import json
import sqlite3
import sys
from hashlib import sha256

import memory

ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT / "plugins/aris-optimization/scripts"))
import optimize as opt


def finance_module():
    sys.path.insert(0,str(ROOT / "plugins/aris-finance/scripts"))
    import finance
    return finance


def theorem(db,case,report=None):
    ctx,goal={"kkt":("BOX@1","KKT@1"),"lifted":("LIFT@1","ERR@1"),
              "t1":("OPT@1","T@1"),"t2":("OPT@1","T@2"),"operator":("BAN@1","OP@1")}[case]
    with closing(memory.connect(db)) as con:
        packet = memory.packet(con,ctx,goal,lean_report=report or ROOT/f"reports/{case}.json")
    lean=packet.get("lean",{})
    valid=lean.get("status")=="RECORDED_KERNEL_CHECK" and lean.get("case")==case
    return {"status":"HISTORICAL_LEMMA" if valid else "STALE_OR_INVALID",
            "case":case,"packet":packet if valid else None,
            "scope":"Reference to a separate formal statement. No numeric input, program or financial claim is thereby verified."}


def term(name,a,b,lo,hi):
    return dict(id=name,a=str(a),b=str(b),lower=str(lo),upper=str(hi))


def market(data):
    """The welfare QP's equality multiplier is a clearing price for this particular market."""
    mf=finance_module()
    proposed=mf.check(data,"equilibrium")
    price=opt.number(data["price"])
    qp=dict(kind="box-budget-v1",context="PRICEQP@1",goal="BESTRESPONSE@1",
            terms=[term(r["id"],r["penalty"],r["value"],r["lower"],r["upper"]) for r in data["agents"]],
            budget=data["supply"],candidate={r["id"]:r["position"] for r in data["agents"]},
            price=str(price))
    trial=opt.check(qp,"kkt")
    match=trial["status"]=="KKT_MATCH"
    if match != (proposed["status"]=="EQUILIBRIUM_CANDIDATE_MATCH"):
        raise ValueError("conflict between finance and optimization")
    # Compute a fresh candidate separately. Never silently replace the original.
    solution=trial["detail"]["solution"]
    qprice=trial["detail"]["solution_price"]
    rebuilt = copy.deepcopy(data)
    rebuilt.update(price=str(qprice),goal="RECOMPUTED@1")
    for agent in rebuilt["agents"]:
        agent["position"]=str(solution[agent["id"]])
    recheck=mf.check(rebuilt,"equilibrium")
    opt.require(recheck["status"]=="EQUILIBRIUM_CANDIDATE_MATCH","recomputed candidate failed clearing")
    return dict(status="ORIGINAL_MATCH" if match else "ORIGINAL_REJECTED",
                submitted=proposed,optimization_input=qp,optimization=trial,recomputed=rebuilt,
                recomputed_check=recheck,price_uniqueness=None)


def portfolio(data, gamma):
    """Single risky asset and cash, zero initial wealth, constant ex ante exposure."""
    mf=finance_module()
    model=mf.check(data,"model")
    opt.require(data["kind"]=="one-period-v1","expected one-period-v1")
    rows=data["states"]
    opt.require(len({r["observation"] for r in rows})==1,"requires identical prior observations")
    opt.require(opt.number(data["entry_fee"])==0,"fees need a different objective")
    opt.require(gamma>0,"positive risk aversion required")
    s0=opt.number(data["price"])
    bound=s0*opt.number(data["limit"])
    dist=[(opt.number(r["p"]),opt.number(r["terminal"])/s0-1) for r in rows]
    mean=sum(p*y for p,y in dist)
    variance=sum(p*(y-mean)**2 for p,y in dist)
    opt.require(variance>0,"zero variance is a different model")
    # x = (notional, cash). On the budget plane cash = -notional.
    curvature=gamma*variance/2
    qp=dict(kind="box-budget-v1",context="PORTQP@1",goal="MEANVAR@1",budget=0,
            terms=[term("notional",curvature,mean,-bound,bound),
                   term("cash",curvature,0,-bound,bound)])
    solve=opt.check(qp,"kkt")
    details=solve["detail"]
    opt.require(solve["status"]=="KKT_MATCH" and details["certificate"]["gap"]==0,
                "optimizer failed certificate")
    z=details["solution"]["notional"]
    cash=details["solution"]["cash"]
    shares=z/s0
    strategy=copy.deepcopy(data)
    strategy["goal"]="OPTIMALHOLDING@1"
    for row in strategy["states"]:
        row.update(holding=str(shares),cash=str(cash))
    feasibility=mf.check(strategy,"admissibility")
    opt.require(feasibility["status"]=="FEASIBLE","rejected by finance")
    payoffs=feasibility["details"]["terminal_wealth"]
    pnl=feasibility["details"]["admissible_expected_pnl"]
    risk=sum(opt.number(r["p"])*(payoffs[r["id"]]-pnl)**2 for r in rows)
    opt.require((pnl,risk,pnl-gamma*risk/2)==(z*mean,z*z*variance,-details["minimum"]),
                "finance and optimization moments disagree")
    return dict(status="CROSS_CHECKED",source_model=model,
                baseline=mf.check(data,"admissibility"),risk_aversion=gamma,
                mean_excess_return=mean,variance_excess_return=variance,
                optimization_input=qp,optimization=solve,proposed_strategy=strategy,finance=feasibility,
                risky_notional=z,shares=shares,cash=cash,expected_pnl=pnl,pnl_variance=risk,
                objective=pnl-gamma*risk/2,
                scope="One period, zero entry fee, zero initial wealth, all states indistinguishable. Synthetic if using example data.")


def run(action,data,gamma=None,db=None,report=None):
    if action=="portfolio":
        opt.require(gamma is not None,"give --gamma")
        result=portfolio(data,opt.number(gamma))
    elif action=="market":
        result=market(data)
    else:
        result=opt.check(data,action)
    case={"kkt":"kkt","market":"kkt","portfolio":"kkt","discretization":"lifted"}.get(action)
    if db or report:
        opt.require(db is not None and case is not None,"--db is supported for portfolio, market, kkt and discretization only")
        result["separate_theorem"]=theorem(db,case,report)
    result.update(action=action,input_sha256=opt.digest(data),
                  run_input_sha256=opt.digest([action,data,gamma]),
                  coordinator_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                  proof_verdict=None,semantic_review="PENDING",writeback=False)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=["portfolio","market","kkt","discretization"])
    p.add_argument("input",type=Path)
    p.add_argument("--gamma")
    p.add_argument("--db",type=Path)
    p.add_argument("--report",type=Path)
    a=p.parse_args()
    try:
        if a.action!="portfolio":
            opt.require(a.gamma is None,"--gamma applies to portfolio only")
        result=run(a.action,opt.load(a.input),a.gamma,a.db,a.report)
        print(json.dumps(result,ensure_ascii=False,indent=2,default=str))
        if result.get("separate_theorem",{}).get("status")=="STALE_OR_INVALID":
            return 1
        return 1 if result["status"]=="ORIGINAL_REJECTED" else opt.exit_code(result["status"])
    except (KeyError,TypeError,ValueError,OSError,sqlite3.Error,ImportError,OverflowError,RecursionError) as err:
        print(json.dumps(dict(status="INPUT_ERROR",reason=str(err),proof_verdict=None),ensure_ascii=False))
        return 2


if __name__=="__main__":
    raise SystemExit(main())
