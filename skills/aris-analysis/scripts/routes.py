"""Inspect an ARIS-Math JSONL snapshot. This is a read-only structural check."""
import argparse
from collections import defaultdict
import json
import re
import sys

ID = re.compile(r"[A-Za-z0-9_.-]+@[1-9][0-9]*")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_keys(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result, "duplicate JSON key")
        result[k] = v
    return result


def load(stream):
    rows = {}
    for number, line in enumerate(stream, 1):
        if not line.strip():
            continue
        row = json.loads(line, object_pairs_hook=unique_keys)
        error = f"line {number}: invalid record"
        require(isinstance(row, dict), error)
        for field in ("id", "ctx", "kind", "name"):
            require(isinstance(row.get(field), str) and row[field].strip(), error)
        key = row["id"]
        require(ID.fullmatch(key) and ID.fullmatch(row["ctx"]) and key not in rows, error)
        require(row["kind"] in ("context", "goal", "route", "memory", "evidence"), error)
        rows[key] = row
    return rows


def check_ref(rows, key, ctx, kind):
    require(isinstance(key, str) and key in rows and rows[key]["ctx"] == ctx
            and rows[key]["kind"] == kind, f"missing, wrong type or cross-context {kind}: {key!r}")


def closure(seeds, edges):
    found = set(seeds)
    todo = list(found)
    while todo:
        for nxt in edges.get(todo.pop(), ()):
            if nxt not in found:
                found.add(nxt)
                todo.append(nxt)
    return found


def cycle(nodes, edges):
    """Return a single cycle in the union graph. Other proof routes can survive."""
    finished = set()
    for start in sorted(nodes):
        if start in finished:
            continue
        path = [start]
        on_path = {start: 0}
        stack = [iter(sorted(edges.get(start, ())))]
        while stack:
            nxt = next(stack[-1], None)
            if nxt is None:
                finished.add(path[-1])
                on_path.pop(path.pop())
                stack.pop()
            elif nxt in on_path:
                return path[on_path[nxt]:] + [nxt]
            elif nxt not in finished:
                on_path[nxt] = len(path)
                path.append(nxt)
                stack.append(iter(sorted(edges.get(nxt, ()))))
    return []


def inspect(rows, ctx, goal, changes, limit):
    check_ref(rows, ctx, ctx, "context")
    check_ref(rows, goal, ctx, "goal")
    goals = set()
    parents, deps, reverse, evidence, routes, notes = [defaultdict(set) for _ in range(6)]
    for key, r in rows.items():
        if r["ctx"] != ctx:
            continue
        kind = r["kind"]
        err = "invalid " + key
        if kind == "context":
            require(key == ctx and r.get("logic") and r.get("assumptions"), err)
        elif kind == "goal":
            goals.add(key)
            require(isinstance(r.get("statement"), str) and r["statement"].strip(), err)
            ps = r.get("derived_from", [])
            require(isinstance(ps, list), err)
            for version in ps:
                check_ref(rows, version, ctx, "goal")
                parents[key].add(version)
        elif kind == "route":
            head = r.get("head")
            check_ref(rows, head, ctx, "goal")
            req = r.get("needs")
            require(isinstance(req, list) and req, err)
            routes[head].add(key)
            for sub in req:
                check_ref(rows, sub, ctx, "goal")
                deps[head].add(sub)
                reverse[sub].add(head)
            require(len(req) == len(set(req)), err + " duplicate premise")
        else:
            target = r.get("target")
            check_ref(rows, target, ctx, "goal")
            if kind == "evidence":
                require(r.get("sign") in ("+", "-") and r.get("stage") in
                        ("reviewed", "withdrawn", "candidate") and r.get("detail"), err)
                evidence[target].add(key)
            else:
                require(r.get("outcome") and r.get("retry_if"), err)
                notes[target].add(key)
    require(not cycle(goals, parents), "circular version history")
    seeds = set()
    changed_routes = set()
    for key in changes:
        require(key in rows and rows[key]["ctx"] == ctx, f"unknown or foreign change: {key}")
        row = rows[key]
        if row["kind"] == "route":
            changed_routes.add(key)
            seeds.add(row["head"])
        elif row["kind"] == "evidence":
            seeds.add(row["target"])
        elif row["kind"] == "context":
            seeds.update(goals)
        elif row["kind"] == "goal":
            seeds.add(key)
        else:
            raise ValueError("a memory note is not a proof dependency")
    affected = closure(seeds, reverse)
    upstream = closure([goal], deps)
    found_cycle = cycle(upstream, deps)
    clipped = set()

    def take(name, values):
        if len(values) > limit:
            clipped.add(name)
        return sorted(values)[:limit]

    def state(g):
        signs = {rows[e]["sign"] for e in evidence[g] if rows[e]["stage"] == "reviewed"}
        return ("CONFLICT" if len(signs) > 1 else "SUPPORTED" if "+" in signs else
                "REFUTED" if "-" in signs else "OPEN")

    def summary(g):
        return {"id": g, "evidence_ledger": state(g), "review_due": g in affected}

    paths = []
    for rid in take("routes", routes[goal]):
        needed = rows[rid]["needs"]
        paths.append({"id": rid, "needs": [summary(g) for g in take(rid, needed)],
                      "changed_dependency": rid in changed_routes or any(g in affected for g in needed),
                      "conflict_or_negative": any(state(g) in ("CONFLICT", "REFUTED") for g in needed)})
    result = {
        "context": ctx, "goal": summary(goal), "origin_only": take("derived_from", parents[goal]),
        "notes": take("notes", notes[goal]), "routes": paths,
        "cycle_in_possible_routes": bool(found_cycle), "cycle_example": found_cycle[:limit],
        "direct_recheck": take("direct", seeds),
        "downstream_recheck": take("downstream", affected - seeds),
        "upstream_conflicts": take("conflicts", {g for g in upstream if state(g) == "CONFLICT"}),
        "scope": "one context, possible dependencies, no automatic invalidation or adoption",
        "proof_verdict": None,
    }
    if len(found_cycle) > limit:
        clipped.add("cycle")
    result["truncated"] = sorted(clipped)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("snapshot", help="ARIS-Math JSONL, or - for stdin")
    ap.add_argument("context")
    ap.add_argument("goal")
    ap.add_argument("--changed", action="append", default=[])
    ap.add_argument("--limit", type=int, default=20, help="max entries per output list")
    args = ap.parse_args()
    try:
        require(1 <= args.limit <= 200, "limit must be in 1..200")
        if args.snapshot == "-":
            rows = load(sys.stdin)
        else:
            with open(args.snapshot, encoding="utf-8-sig") as f:
                rows = load(f)
        report = inspect(rows, args.context, args.goal, args.changed, args.limit)
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        print(json.dumps({"error": str(exc), "proof_verdict": None}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
