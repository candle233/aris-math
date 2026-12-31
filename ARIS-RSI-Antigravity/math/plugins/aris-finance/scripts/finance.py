"""Small deterministic checks for the six ARIS Finance workflows. Python 3.10+."""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
from fractions import Fraction as F
from pathlib import Path
from hashlib import sha256
from collections import defaultdict
import argparse
import json
import re


def require(ok, why):
    if not ok:
        raise ValueError(why)


def unique(pairs):
    out = {}
    for k, v in pairs:
        require(k not in out, f"duplicate field {k}")
        out[k] = v
    return out


def load(path):
    data = Path(path).read_bytes()
    require(len(data) <= 4_000_000, "split data into smaller input files")
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique)


def digest(d):
    raw = json.dumps(d, sort_keys=True, ensure_ascii=False, allow_nan=False,
                     separators=(",", ":")).encode()
    return sha256(raw).hexdigest()


def fields(d, names):
    require(type(d) is dict, "object required")
    want = set(names.split())
    require(set(d) == want, f"missing or unexpected fields: {sorted(set(d)^want)}")


def text(x):
    require(type(x) is str and x and x.strip() == x, "nonblank string required")
    return x


def num(x):
    require(type(x) in (str,int) and len(str(x)) <= 70 and
            re.fullmatch(r"-?\d+(?:\.\d+|/[1-9]\d*)?",str(x),flags=re.ASCII),
            "use an integer or exact number string, e.g. 1/2 or 0.5")
    return F(x)


def identifiers(arr):
    require(type(arr) is list and 1 <= len(arr) <= 10000, "expected 1–10000 records")
    names = [text(x["id"]) for x in arr]
    require(len(set(names)) == len(arr), "duplicate row ID")


def one_period(d, action):
    fields(d, "context goal kind price limit entry_fee states")
    price, limit, fee = map(num, (d["price"],d["limit"],d["entry_fee"]))
    require(price > 0 and limit > 0 and fee >= 0, "invalid price, limit or cost")
    rows = d["states"]
    identifiers(rows)
    cells = defaultdict(list)
    for row in rows:
        fields(row, "id observation p terminal holding cash")
        i, obs = row["id"], text(row["observation"])
        p, terminal, q, cash = [num(row[k]) for k in ("p","terminal","holding","cash")]
        require(p > 0 and terminal >= 0, "positive state probabilities and nonnegative prices required")
        cells[obs].append((i,p,terminal,q,cash))
    require(sum(r[1] for cell in cells.values() for r in cell) == 1, "physical probabilities must sum to one")
    if action == "model":
        return "MODEL_PARSED", dict(states=len(rows), information_cells=len(cells),
                assumptions=["one asset","zero rate","zero initial wealth","shorts and borrowing allowed",
                             "one entry fee per unit","no terminal liquidation fee",
                             "observation labels define pre-trade information"])
    if action == "stochastic":
        results = []
        for obs, cell in cells.items():
            mass = sum(r[1] for r in cell)
            conditional = sum(r[1]*r[2] for r in cell) / mass
            results.append(dict(observation=obs,mass=mass,conditional_terminal=conditional,
                                drift=conditional-price))
        return "CONDITIONAL_MEANS_COMPUTED", dict(measure="P",cells=results,
            price_martingale_under_P=all(x["drift"] == 0 for x in results),
            scope="One-step price only. No pricing measure or continuous-time claim.")
    if action == "admissibility":
        bad = []
        payoffs = {}
        mean = F(0)
        for obs, cell in cells.items():
            if len({r[3] for r in cell}) != 1:
                bad.append(["HOLDING_NOT_OBSERVABLE",obs])
            if len({r[4] for r in cell}) != 1:
                bad.append(["CASH_NOT_OBSERVABLE",obs])
            for i,p,s,q,cash in cell:
                if abs(q) > limit:
                    bad.append(["POSITION_LIMIT",i])
                if cash + price*q + fee*abs(q) != 0:
                    bad.append(["INITIAL_BUDGET",i])
                payoffs[i] = cash + q*s
                mean += p*payoffs[i]
        return ("INFEASIBLE" if bad else "FEASIBLE"), dict(violations=bad,terminal_wealth=payoffs,
                arithmetic_mean=mean,admissible_expected_pnl=None if bad else mean)
    require(action == "counterexample", "use model, stochastic, admissibility or counterexample for one-period-v1")
    # Search one observation cell at a time. The candidate is zero off that cell.
    for obs, cell in cells.items():
        for q in (limit,-limit):
            cash = -price*q - fee*abs(q)
            payoff = {i:cash+q*s for i,p,s,_,_ in cell}
            if min(payoff.values()) >= 0 and max(payoff.values()) > 0:
                return "ARBITRAGE_WITNESS",dict(challenge="no arbitrage in the stated model",
                    nonzero_cell=obs,holding=q,cash=cash,elsewhere_holding=0,elsewhere_cash=0,
                    terminal_wealth={r["id"]:payoff.get(r["id"],F(0)) for r in rows},
                    scope="Model-level candidate, independent of the submitted strategy.")
    return "NO_WITNESS_FOUND",dict(scope="Single-cell long/short search only. No general theorem issued.")


def quadratic(d, action):
    fields(d,"context goal kind price supply agents")
    price,supply = num(d["price"]),num(d["supply"])
    identifiers(d["agents"])
    best, wrong, total = {}, [], F(0)
    for a in d["agents"]:
        fields(a,"id value penalty lower upper position")
        v,g,lo,hi,q = [num(a[k]) for k in ("value","penalty","lower","upper","position")]
        require(g > 0 and lo <= hi, "positive penalty and ordered bounds required")
        best[a["id"]] = max(lo, min(hi, (v-price)/g))
        if q != best[a["id"]]:
            wrong.append(a["id"])
        total += q
    if action == "model":
        return "MODEL_PARSED",dict(agents=len(best),objective="(value-price)*q - penalty*q^2/2 on [lower,upper]")
    require(action == "equilibrium", "use equilibrium for quadratic-market-v1")
    return ("EQUILIBRIUM_CANDIDATE_MATCH" if not wrong and total==supply else "EQUILIBRIUM_MISMATCH"),dict(
        best_responses=best,nonoptimal=wrong,clearing_residual=total-supply,
        scope="Fixed price-taking quadratic market. No uniqueness, stability or calibration claim.")


def instant(x):
    d = datetime.fromisoformat(text(x).replace("Z","+00:00"))
    require(d.tzinfo is not None and d.utcoffset()==timedelta(), "use explicit UTC time")
    return d.astimezone(timezone.utc)


def empirical(d, action):
    fields(d,"context goal kind cutoff horizon_seconds rows")
    require(action in ("model","empirical"), "use empirical for event-study-v1")
    seconds = d["horizon_seconds"]
    require(type(seconds) is int and 0 < seconds <= 31536000, "invalid horizon")
    cutoff = instant(d["cutoff"])
    identifiers(d["rows"])
    reasons, test = [], []
    splits = set()
    for row in d["rows"]:
        fields(row,"id split available signal fill end gross benchmark cost")
        i, split = row["id"],row["split"]
        require(split in ("train","test"),"split must be train or test")
        splits.add(split)
        available,signal,fill,end = [instant(row[k]) for k in ("available","signal","fill","end")]
        gross,base,cost = [num(row[k]) for k in ("gross","benchmark","cost")]
        require(cost >= 0, "cost must be nonnegative")
        if not available <= signal < fill < end:
            reasons.append([i,"EVENT_ORDER"])
        if end-fill != timedelta(seconds=seconds):
            reasons.append([i,"HORIZON_MISMATCH"])
        if split=="train" and end>=cutoff:
            reasons.append([i,"TRAIN_LABEL_CROSSES_CUTOFF"])
        if split=="test":
            if signal<cutoff:
                reasons.append([i,"TEST_BEFORE_CUTOFF"])
            test.append(gross-base-cost)
    if action=="model":
        return "MODEL_PARSED",dict(horizon_seconds=seconds,rows=len(d["rows"]),splits=sorted(splits))
    if splits != {"train","test"}:
        reasons.append([None,"NEED_TRAIN_AND_TEST"])
    return ("TIMELINE_BLOCKED" if reasons else "TIMELINE_CHECKED"),dict(
        violations=reasons, test_size=len(test), mean_test_net_excess=None if reasons else sum(test)/len(test),
        scope="User-supplied return units and timestamps. No statistical significance or full leakage audit.")


def check(d, action):
    require(type(d) is dict,"input should be an object")
    for key in ("context","goal"):
        require(re.fullmatch(r"[A-Za-z0-9_.-]+@[1-9][0-9]*",text(d[key])), "use versioned IDs")
    handler={"one-period-v1":one_period, "quadratic-market-v1":quadratic,
             "event-study-v1":empirical}.get(text(d["kind"]))
    require(handler, "unsupported model, keep the question open")
    status,details = handler(d,action)
    return dict(action=action,context=d["context"],goal=d["goal"],model_kind=d["kind"],
                input_sha256=digest(d),script_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                status=status,details=details,semantic_review="PENDING",proof_verdict=None)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("model","stochastic","admissibility","equilibrium","counterexample","empirical"))
    p.add_argument("file",type=Path)
    opts=p.parse_args()
    try:
        report=check(load(opts.file),opts.action)
    except (KeyError,TypeError,ValueError,OverflowError,OSError,RecursionError) as err:
        print(json.dumps(dict(status="INPUT_ERROR",reason=str(err),proof_verdict=None),ensure_ascii=False))
        return 2
    print(json.dumps(report,ensure_ascii=False,indent=2,default=str,allow_nan=False))
    return 1 if report["status"] in {"INFEASIBLE","TIMELINE_BLOCKED","EQUILIBRIUM_MISMATCH","ARBITRAGE_WITNESS"} else 0


if __name__=="__main__":
    raise SystemExit(main())
