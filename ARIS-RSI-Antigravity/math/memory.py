"""Single-project, rebuildable research index. Requires Python 3.10+ and SQLite FTS5 trigram."""
import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from contextlib import closing
from logic import possible, variables


def pack(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def nbytes(x):
    return len(pack(x).encode("utf-8"))


SCHEMA = """
CREATE TABLE obj(id TEXT PRIMARY KEY,ctx TEXT NOT NULL,kind TEXT,name TEXT,raw TEXT);
CREATE INDEX by_ctx ON obj(ctx,kind,id);
CREATE TABLE alias(term TEXT, id TEXT, PRIMARY KEY(term,id));
CREATE VIRTUAL TABLE words USING fts5(id UNINDEXED, body, tokenize='trigram');
CREATE TABLE route(id TEXT PRIMARY KEY, head TEXT);
CREATE INDEX methods ON route(head,id);
CREATE TABLE need(step TEXT, goal TEXT, PRIMARY KEY(step,goal));
CREATE INDEX used_by ON need(goal,step);
CREATE TABLE ev(id TEXT PRIMARY KEY, target TEXT, sign TEXT, stage TEXT);
CREATE INDEX ev_for ON ev(target,stage,sign,id);
CREATE TABLE note(target TEXT, id TEXT, PRIMARY KEY(target,id));
CREATE TABLE parent(child TEXT, ancestor TEXT, PRIMARY KEY(child,ancestor));
CREATE INDEX origins ON parent(ancestor,child);
"""
ID = re.compile(r"[A-Za-z0-9_.-]+@[1-9][0-9]*")


def require(test, reason):
    if not test:
        raise ValueError(reason)


def build(source, destination):
    """Validate one complete JSONL snapshot and replace only the derived cache."""
    dst = Path(destination).resolve()
    require(dst.suffix == ".sqlite" and dst != Path(source).resolve(),
            "use a separate .sqlite cache path")
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dst.parent)
    os.close(fd)
    try:
        with closing(sqlite3.connect(tmp)) as c, c:
            c.executescript(SCHEMA)
            with open(source, encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    i, ctx, k, title = (row[x] for x in ("id","ctx","kind","name"))
                    require(ID.fullmatch(i) and ID.fullmatch(ctx), "unversioned id")
                    require(isinstance(title,str) and title.strip(), "empty name")
                    require(k in {"context","goal","route","evidence","memory"}, k)
                    if k == "context":
                        require(ctx == i and row["assumptions"] and row["logic"], i)
                    if k == "goal":
                        require(row["statement"], i)
                        if "bool_expr" in row:
                            variables(row["bool_expr"])
                        for p in row.get("derived_from", []):
                            require(p != i, "self-parent")
                            c.execute("INSERT INTO parent VALUES(?,?)", (i,p))
                    if k == "route":
                        require(isinstance(row["needs"],list) and row["needs"], i)
                        c.execute("INSERT INTO route VALUES(?,?)",(i,row["head"]))
                        for g in row["needs"]:
                            c.execute("INSERT INTO need VALUES(?,?)",(i,g))
                    if k == "evidence":
                        require(row["sign"] in ("+","-") and row["detail"],i)
                        require(row["stage"] in ("reviewed","candidate","withdrawn"),i)
                        c.execute("INSERT INTO ev VALUES(?,?,?,?)",
                                  (i,row["target"],row["sign"],row["stage"]))
                    if k == "memory":
                        require(row["outcome"] and row["retry_if"],i)
                        c.execute("INSERT INTO note VALUES(?,?)",(row["target"],i))
                    c.execute("INSERT INTO obj VALUES(?,?,?,?,?)",(i,ctx,k,title,pack(row)))
                    for alias in {title, i, *row.get("aliases",[])}:
                        c.execute("INSERT INTO alias VALUES(?,?)",(alias.casefold(),i))
                    body = " ".join([title,*row.get("aliases",[]),
                                     str(row.get("statement","")),str(row.get("detail",""))])
                    c.execute("INSERT INTO words VALUES(?,?)",(i,body))
            bad = c.execute("""
                WITH refs(i,g,k) AS (
                  SELECT id,ctx,'context' FROM obj UNION ALL
                  SELECT id,head,'goal' FROM route UNION ALL
                  SELECT step,goal,'goal' FROM need UNION ALL
                  SELECT id,target,'goal' FROM ev UNION ALL
                  SELECT id,target,'goal' FROM note UNION ALL
                  SELECT child,ancestor,'goal' FROM parent)
                SELECT x.i,x.g FROM refs x JOIN obj a ON a.id=x.i
                LEFT JOIN obj b ON b.id=x.g
                WHERE b.id IS NULL OR b.kind!=x.k OR b.ctx!=a.ctx LIMIT 1""").fetchone()
            require(not bad, f"missing, mistyped or cross-context reference: {bad}")
            count = c.execute("SELECT count(*) FROM obj").fetchone()[0]
        os.replace(tmp,dst)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return {"indexed":count}


def connect(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)


def get(c, ctx, i):
    row = c.execute("SELECT raw FROM obj WHERE ctx=? AND id=?",(ctx,i)).fetchone()
    require(row is not None, "object not in this context")
    return json.loads(row[0])


def search(c, ctx, text, limit=5):
    require(0 < limit <= 50 and text.strip(), "invalid search or limit")
    # Exact aliases are particularly important for two-character Chinese terms.
    res = list(c.execute("""SELECT o.id,o.kind,o.name FROM alias a
        JOIN obj o ON o.id=a.id WHERE a.term=? AND o.ctx=?
        ORDER BY a.id LIMIT ?""",(text.casefold(),ctx,limit)))
    if len(text)>=3 and len(res)<limit:
        term = '"' + text.replace('"','""') + '"'
        matches = c.execute("""SELECT o.id,o.kind,o.name FROM words w
            JOIN obj o ON o.id=w.id WHERE words MATCH ? AND o.ctx=?
            ORDER BY bm25(words),o.id LIMIT ?""",(term,ctx,limit))
        for m in matches:
            if m not in res:
                res.append(m)
            if len(res)==limit: break
    return {"matches":[dict(zip(["id","kind","name"],r)) for r in res],
            "mode":"exact_alias_only" if len(text)<3 else "alias_then_trigram"}


def ledger(c, i):
    # These are evidence tags on a record. They cannot certify a theorem.
    signs = {r[0] for r in c.execute(
        "SELECT DISTINCT sign FROM ev WHERE target=? AND stage='reviewed'",(i,))}
    status = {frozenset():"OPEN",frozenset("+"):"SUPPORTED",
              frozenset("-"):"REFUTED",frozenset("+-"):"CONFLICT"}[frozenset(signs)]
    refs = list(c.execute("SELECT id,sign,stage FROM ev WHERE target=? ORDER BY id LIMIT 5",(i,)))
    return {"id":i,"ledger":status,"evidence":refs[:4],"more_evidence":len(refs)>4}


def packet(c, ctx, target, budget=4096, lean_report=None):
    """One hop, fail closed on truncation. Budget measures UTF-8 JSON excluding newline."""
    require(budget>=192,"budget too small for a safe response")
    goal = get(c,ctx,target)
    require(goal["kind"]=="goal","expected a goal")
    scope = get(c,ctx,ctx)
    info = {"ctx":ctx,"logic":scope["logic"],"assumptions":scope["assumptions"],
            "goal":{**ledger(c,target),"statement":goal["statement"]},
            "routes":[],"premises":{},"memories":[],"complete_one_hop":True,
            "proof_verdict":None}
    if lean_report is not None:
        from lean_bridge import reference
        info["lean"]=reference(c,ctx,target,lean_report)
    if goal.get("bool_expr"): info["goal"]["bool_expr"]=goal["bool_expr"]
    if goal.get("derived_from"): info["goal"]["derived_from"]=goal["derived_from"]
    def incomplete():
        info["complete_one_hop"]=False
    if info["goal"]["more_evidence"]: incomplete()
    routes = list(c.execute("""SELECT r.id,o.name FROM route r JOIN obj o ON o.id=r.id
                               WHERE r.head=? ORDER BY r.id LIMIT 9""",(target,)))
    if len(routes)>8: incomplete()
    for step,name in routes[:8]:
        reqs = [x[0] for x in c.execute(
                "SELECT goal FROM need WHERE step=? ORDER BY goal LIMIT 13",(step,))]
        if len(reqs)>12:
            incomplete()
            info["routes"].append({"id":step,"label":name,"state":"EXPAND_ROUTE"})
            continue
        for dep in reqs:
            if dep not in info["premises"]:
                p = ledger(c,dep)
                p["name"]=get(c,ctx,dep)["name"]
                if p["more_evidence"]: incomplete()
                info["premises"][dep]=p
        states={info["premises"][i]["ledger"] for i in reqs}
        state=("HOLD" if "CONFLICT" in states or target in reqs else
               "UNUSABLE" if "REFUTED" in states else
               "NEEDS_WORK" if "OPEN" in states else "CHECK_RULE")
        info["routes"].append({"id":step,"label":name,"all_of":reqs,"state":state})
    notes = list(c.execute("SELECT id FROM note WHERE target=? ORDER BY id LIMIT 5",(target,)))
    if len(notes)>4: incomplete()
    for (key,) in notes[:4]:
        n=get(c,ctx,key)
        info["memories"].append({k:n[k] for k in ("id","name","outcome","retry_if")})
    if nbytes(info)<=budget: return info
    # Never silently cut a quantifier, negative finding or assumption.
    short={"complete_one_hop":False,"reason":"BUDGET_EXCEEDED",
           "needed_bytes_for_preview":nbytes(info),"next":"raise budget or get goal and context by id",
           "proof_verdict":None}
    require(nbytes(short)<=budget,"budget too small")
    return short


def impact(c,ctx,i,limit=50):
    """Conservative candidates to review. Excludes history-only links; cycles terminate."""
    require(get(c,ctx,i)["kind"]=="goal" and 0<limit<=500,"invalid impact query")
    rows=[v[0] for v in c.execute("""WITH RECURSIVE affected(x) AS (
          SELECT ? UNION SELECT r.head FROM affected a
          JOIN need n ON n.goal=a.x JOIN route r ON r.id=n.step)
        SELECT x FROM affected WHERE x!=? LIMIT ?""",(i,i,limit+1))]
    return {"review_candidates":sorted(rows[:limit]),"more":len(rows)>limit,
            "automatic_retractions":[]}


def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="op",required=True)
    b=sub.add_parser("build")
    b.add_argument("source")
    b.add_argument("db")
    b=sub.add_parser("logic")
    b.add_argument("expr")
    b.add_argument("known",nargs="?",default="{}")
    for command in ("get","search","packet","impact"):
        b=sub.add_parser(command)
        for arg in ("db","ctx","key"): b.add_argument(arg)
        if command=="packet":
            b.add_argument("--bytes",type=int,default=4096)
            b.add_argument("--lean-report",type=Path)
    a=p.parse_args()
    if a.op=="logic": out=possible(json.loads(a.expr),json.loads(a.known))
    elif a.op=="build": out=build(a.source,a.db)
    else:
        with closing(connect(a.db)) as c:
            if a.op=="packet": out=packet(c,a.ctx,a.key,a.bytes,a.lean_report)
            else: out={"get":get,"search":search,"impact":impact}[a.op](c,a.ctx,a.key)
    print(pack(out))


if __name__=="__main__":
    main()
