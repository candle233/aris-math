"""Exact reference routines for a separable resource-allocation QP and a lifted linear residual.
The reports describe rational calculations. They do not approve a theorem or an application.
"""
from __future__ import annotations
import argparse
from dataclasses import dataclass
from fractions import Fraction as F
from hashlib import sha256
import json
from pathlib import Path
import re


def require(flag, msg):
    if not flag:
        raise ValueError(msg)


def pairs(items):
    out = {}
    for k, v in items:
        require(k not in out, "duplicate key: " + k)
        out[k] = v
    return out


def load(path):
    raw = Path(path).read_bytes()
    require(len(raw) <= 1_000_000, "input exceeds 1 MB")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)


def digest(x):
    return sha256(json.dumps(x, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",",":")).encode()).hexdigest()


def number(v):
    require(type(v) in (str, int) and len(str(v)) <= 64 and re.fullmatch(
        r"-?[0-9]+(?:\.[0-9]+|/[1-9][0-9]*)?",str(v)), "use integers or exact decimal/fraction strings")
    return F(v)


def keys(x, required, optional=""):
    require(type(x) is dict and set(required.split()) <= set(x)
            <= set((required+" "+optional).split()), "invalid fields, expected "+required+"; optional "+optional)


@dataclass(frozen=True)
class Term:
    name: str
    a: F
    b: F
    lower: F
    upper: F


def parse_box(d):
    keys(d, "context goal kind budget terms", "candidate price direction step")
    terms = d["terms"]
    require(type(terms) is list and 1 <= len(terms) <= 128, "need 1–128 terms")
    rows = []
    for item in terms:
        keys(item,"id a b lower upper")
        name = item["id"]
        require(type(name) is str and name.strip() == name and name, "bad coordinate name")
        r = Term(name, *(number(item[k]) for k in ("a","b","lower","upper")))
        require(r.a > 0 and r.lower <= r.upper, "need positive curvature and ordered bounds")
        rows.append(r)
    ids = {r.name for r in rows}
    require(len(ids) == len(rows), "duplicate coordinate")
    budget = number(d["budget"])
    require(sum(r.lower for r in rows) <= budget <= sum(r.upper for r in rows), "infeasible budget")
    def vector(k):
        if k not in d:
            return None
        v = d[k]
        require(type(v) is dict and set(v) == ids, k+" must include each coordinate exactly once")
        return [number(v[r.name]) for r in rows]
    x, direction = vector("candidate"), vector("direction")
    price = number(d["price"]) if "price" in d else None
    step = number(d.get("step","1/10"))
    require(step > 0 and ("step" not in d or direction is not None), "step requires direction and step > 0")
    return rows, budget, x, price, direction, step


def primal(rows, x):
    return sum(r.a*t*t/2 - r.b*t for r,t in zip(rows,x))


def at_price(rows, p):
    return [min(r.upper, max(r.lower, (r.b-p)/r.a)) for r in rows]


def solve(rows, budget):
    # Sum of clipped best responses is continuous piecewise affine and decreasing.
    knots = sorted({r.b-r.a*t for r in rows for t in (r.lower,r.upper)})
    prev = None
    for p in knots:
        x = at_price(rows,p)
        s = sum(x)
        if s == budget:
            return x,p
        if s < budget:
            require(prev is not None, "budget above feasible interval")
            t, v = prev
            price = t+(p-t)*(v-budget)/(v-s)
            sol = at_price(rows,price)
            require(sum(sol)==budget,"internal equality residual")
            return sol,price
        prev = p,s
    raise ValueError("budget below feasible interval")


def certificate(rows,budget,x,p):
    bad=[]
    duals={}
    if sum(x)!=budget:
        bad.append(["BUDGET",str(sum(x)-budget)])
    for r,t in zip(rows,x):
        if not r.lower<=t<=r.upper:
            bad.append(["BOUND",r.name])
        g=r.a*t-r.b+p
        mu,nu=max(g,F(0)),max(-g,F(0))
        c1,c2=mu*(t-r.lower),nu*(r.upper-t)
        if c1 or c2:
            bad.append(["COMPLEMENTARITY",r.name])
        duals[r.name]=dict(lower=mu,upper=nu,stationarity=g-mu+nu,
                           lower_product=c1,upper_product=c2)
    feasible=not any(v[0] in {"BUDGET","BOUND"} for v in bad)
    minimizers=at_price(rows,p)
    lower_bound=primal(rows,minimizers)+p*(sum(minimizers)-budget)
    gap=primal(rows,x)-lower_bound if feasible else None
    return dict(valid=not bad,feasible=feasible,multipliers=duals,price=p,violations=bad,
                candidate_value=primal(rows,x),dual_value=lower_bound,gap=gap)


def chord_price(rows, x, y, default):
    # On a moving coordinate the reduced gradient must vanish at BOTH endpoints.
    fixed_prices = {r.b-r.a*t for r,t,u in zip(rows,x,y) if t!=u or r.lower<t<r.upper}
    if len(fixed_prices)>1:
        return None
    price=next(iter(fixed_prices),default)
    return price if at_price(rows,price)==x else None


def side(rows,budget,x,p,direction,step):
    for reduction in range(25):
        moved=[Term(r.name,r.a,r.b+step*v,r.lower,r.upper) for r,v in zip(rows,direction)]
        y,q=solve(moved,budget)
        first=chord_price(rows,x,y,p)
        last=chord_price(moved,y,x,q)
        if first is not None and last is not None:
            # Box constraints and the equality are affine. Fixed coordinates keep a
            # common face. Moving coordinates have zero reduced gradient throughout.
            return dict(signed_step=step,endpoint_prices=[first,last],halvings=reduction,
                        slope={r.name:(t-u)/step for r,t,u in zip(rows,y,x)})
        step/=2
    return None


def box(d,action):
    rows,budget,x,p,direction,step=parse_box(d)
    solution,price=solve(rows,budget)
    as_map=lambda v:{r.name:t for r,t in zip(rows,v)}
    if x is None: x=solution
    if p is None: p=price
    result=dict(solution=as_map(solution),solution_price=price,minimum=primal(rows,solution),
                candidate=as_map(x),candidate_source="input" if "candidate" in d else "solver",
                price_source="input" if "price" in d else "solver",
                candidate_equals_solution=x==solution)
    if action=="model":
        result.update(curvature_lower_bound=min(r.a for r in rows),
                      feasible_budget=[sum(r.lower for r in rows),sum(r.upper for r in rows)])
        return "MODEL_SOLVED",result
    if action in ("kkt","duality"):
        cert=certificate(rows,budget,x,p)
        result["certificate"]=cert
        if action=="kkt":
            return ("KKT_MATCH" if cert["valid"] else "KKT_MISMATCH"),result
        if not cert["feasible"]:
            return "PRIMAL_INFEASIBLE",result
        return ("ZERO_GAP" if cert["gap"]==0 else "POSITIVE_GAP"),result
    require(action in ("sensitivity","counterexample") and direction is not None,
            "supply a direction for sensitivity or counterexample")
    left=side(rows,budget,solution,price,direction,-step)
    right=side(rows,budget,solution,price,direction,step)
    result.update(left=left,right=right,perturbation="b(t)=b+t*direction, optimizer at t=0",
                  derivative=None)
    if not left or not right:
        return "LOCAL_ANALYSIS_UNRESOLVED",result
    different = left["slope"]!=right["slope"]
    if not different:
        result["derivative"]=left["slope"]
    if action=="counterexample":
        result["challenged_claim"]="Every such affine-parameter strictly convex box QP has a differentiable optimizer."
        return ("KINK_WITNESS" if different else "NO_LOCAL_WITNESS"),result
    return ("NONDIFFERENTIABLE" if different else "PARAMETER_DERIVATIVE"),result


def matrix(x):
    require(type(x) is list and 0<len(x)<=16 and type(x[0]) is list and 0<len(x[0])<=16 and
            all(type(row) is list and len(row)==len(x[0]) for row in x),
            "need rectangular matrices between 1 and 16 per axis")
    return [[number(t) for t in row] for row in x]


def inv(A):
    n=len(A)
    require(len(A[0])==n,"A must be square")
    m=[row+[F(i==j) for j in range(n)] for i,row in enumerate(A)]
    for k in range(n):
        h=next((j for j in range(k,n) if m[j][k]),None)
        require(h is not None,"A is singular")
        m[k],m[h]=m[h],m[k]
        m[k]=[u/m[k][k] for u in m[k]]
        for j in range(n):
            if j!=k:
                m[j]=[a-m[j][k]*b for a,b in zip(m[j],m[k])]
    return [row[n:] for row in m]


def mul(A,B):
    require(len(A[0])==len(B),"composition dimension mismatch")
    return [[sum(a*b for a,b in zip(row,col)) for col in zip(*B)] for row in A]


def add(A,B,sign=1):
    require(len(A)==len(B) and len(A[0])==len(B[0]),"addition dimension mismatch")
    return [[a+sign*b for a,b in zip(r,s)] for r,s in zip(A,B)]


def norm(A):
    return max(sum(abs(t) for t in row) for row in A)


def lifted(d,action):
    keys(d,"context goal kind A B D I R")
    require(action in ("model","discretization"),"use discretization for lifted-v1")
    A,B,D,I,R=[matrix(d[k]) for k in ("A","B","D","I","R")]
    T=inv(A)
    Dh=[[-t for t in row] for row in mul(T,B)]
    RD=mul(R,D)
    error=norm(add(mul(I,Dh),D,-1))
    residual=norm(add(B,mul(A,RD)))
    approximation=norm(add(mul(I,RD),D,-1))
    bound=norm(I)*norm(T)*residual+approximation
    require(error<=bound,"computed inequality failed")
    return "LIFTED_BOUND_CHECKED",dict(norm="induced infinity norm",Dh=Dh,error=error,
                  lift_norm=norm(I),inverse_norm=norm(T),residual=residual,
                  approximation_error=approximation,bound=bound,convergence=None)


def check(d, action):
    require(type(d) is dict,"object required")
    for k in ("context","goal"):
        require(type(d.get(k)) is str and re.fullmatch(r"[A-Za-z0-9_.-]+@[1-9][0-9]*",d[k]),
                "context and goal require versioned IDs")
    fn={"box-budget-v1":box,"lifted-v1":lifted}.get(d["kind"])
    require(fn is not None,"unsupported model")
    status,detail=fn(d,action)
    return dict(context=d["context"],goal=d["goal"],action=action,status=status,detail=detail,
                input_sha256=digest(d),script_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                proof_verdict=None,semantic_review="PENDING")


def exit_code(status):
    return int(status in {"KKT_MISMATCH","PRIMAL_INFEASIBLE","POSITIVE_GAP",
                          "KINK_WITNESS","NONDIFFERENTIABLE","LOCAL_ANALYSIS_UNRESOLVED"})


def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("action",choices=["model","kkt","duality","sensitivity","discretization","counterexample"])
    a.add_argument("file",type=Path)
    args=a.parse_args()
    try:
        report=check(load(args.file),args.action)
        print(json.dumps(report,ensure_ascii=False,default=str,indent=2))
        return exit_code(report["status"])
    except (ValueError,KeyError,OSError,TypeError,OverflowError,RecursionError) as err:
        print(json.dumps(dict(status="INPUT_ERROR",reason=str(err),proof_verdict=None),ensure_ascii=False))
        return 2


if __name__=="__main__":
    raise SystemExit(main())
