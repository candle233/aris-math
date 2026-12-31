"""Pure research state transitions. Execution never confers proof authority."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import io
import re
import sqlite3
import time
import unicodedata

from tools import iteration_log
from tools.claim_ledger import routes
from . import cycle
from .journal import digest, encode, require

METHODS = ("falsify", "derive", "decompose", "alternate", "check_rule", "recheck")
KINDS = {"observation", "counterexample_candidate", "proof_candidate", "route_blocked",
         "no_progress", "gap", "decomposition", "tool_failure", "input_invalid", "negative_finding",
         "review", "directions"}


def text(value, key):
    require(isinstance(value, str) and value.strip(), "missing " + key)
    return value


def graph(snapshot, ctx, goal):
    require(isinstance(snapshot, list) and snapshot, "a complete snapshot is required")
    rows = routes.load(io.StringIO("\n".join(map(encode, snapshot))))
    routes.inspect(rows, ctx, goal, [], max(1, len(rows)))
    context = rows[ctx]
    require(isinstance(context["assumptions"], list)
            and all(isinstance(a, str) and a.strip() for a in context["assumptions"]),
            "assumptions must be an array of explicit hypotheses")
    require(not any(r.get("truncated") for r in rows.values() if r["ctx"] == ctx),
            "truncated input graph requires review")
    # Foreign records are not packed into the run, even if supplied by a multi-project export.
    for row in rows.values():
        if row["kind"] == "goal":
            row.setdefault("scope", "exact context")
            text(row["scope"], "scope")
        refs = row.get("references", [])
        require(isinstance(refs, list) and all(isinstance(ref, str)
                and re.fullmatch(r"[^/]+@\d+/[^/]+#[0-9a-f]{64}", ref) for ref in refs),
                "references must pin document, revision, object and SHA-256")
    return {k: r for k, r in rows.items() if r["ctx"] == ctx}


def canonical(detail):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", detail)).strip()


def signature(context, goal):
    return digest([context, {k: v for k, v in goal.items() if k != "wiki_goal"}])


def prepare_reply(state, task, reply):
    """Validate a single result and allocate any *new* IDs in the scheduler."""
    require(isinstance(reply, dict) and reply.get("type") in KINDS, "unsupported observation")
    kind, target = reply["type"], task["target"]
    require(set(reply) <= {"type", "target", "detail", "source_ref", "revision_statement",
                           "route", "artifact", "subgoals", "rule", "revision_scope",
                           "quantifiers", "domain", "uncertain", "options", "checks", "verdict", "issues"}, "unexpected reply fields")
    if kind != "no_progress" or "target" in reply:
        require(reply.get("target") == target, "wrong or stale response target")
    if kind != "no_progress":
        text(reply.get("detail"), "detail")
    if "artifact" in reply:
        require(isinstance(reply["artifact"], dict), "artifact must be an object")
    if kind == "observation" or "source_ref" in reply:
        text(reply.get("source_ref"), "source_ref")
    if "detail" in reply:
        text(reply["detail"], "detail")
    require("route" not in reply or reply["route"] == task["route"], "response route mismatch")
    if kind == "route_blocked":
        require(task["route"] and reply.get("route") == task["route"], "wrong route")
    rows = state["rows"]
    changes = cycle.special_reply(state, task, reply, canonical)
    if "revision_statement" in reply:
        require(kind in ("counterexample_candidate", "gap"), "only a challenge or gap can revise")
        statement = text(reply["revision_statement"], "revision_statement")
        base = target.rsplit("@", 1)[0]
        versions = [k for k in rows if k.rsplit("@", 1)[0] == base]
        require(not any(canonical(rows[k].get("statement", "")) == canonical(statement)
                        for k in versions), "revision repeats an existing statement")
        new = f"{base}@{max(int(k.rsplit('@', 1)[1]) for k in versions) + 1}"
        changes.append({"kind": "goal", "id": new, "ctx": state["ctx"],
                        "name": rows[target]["name"], "statement": statement, "derived_from": [target],
                        "scope": reply.get("revision_scope", "exact context"),
                        "domain": reply.get("domain", state["rows"][state["ctx"]].get("domain")),
                        "quantifiers": reply.get("quantifiers", "as stated")})
        if task["route"] and target != state["head"]:
            # Keep the old route and evidence; a replacement premise creates a
            # fresh implication obligation, never a certificate for the parent.
            parent = rows[task["route"]]
            if target in parent["needs"]:
                changes.append({"id": "repair-" + digest([parent, new])[:20] + "@1",
                                "kind": "route", "ctx": state["ctx"], "head": parent["head"],
                                "name": "Recheck " + parent["name"], "revises": parent["id"],
                                "needs": [new if key == target else key for key in parent["needs"]]})
    if kind == "decomposition":
        claims = reply.get("subgoals")
        require(isinstance(claims, list) and 1 <= len(claims) <= 32, "invalid subgoals")
        rule = text(reply.get("rule"), "rule")
        needs = []
        for claim in claims:
            require(isinstance(claim, dict) and set(claim) <= {"id", "statement", "scope", "name"},
                    "invalid subgoal")
            key = text(claim.get("id"), "subgoal ID")
            require(key != target and key not in needs, "circular or duplicate subgoal")
            if key not in rows:
                changes.append({"id": key, "kind": "goal", "name": claim.get("name", key),
                                "ctx": state["ctx"], "statement": text(claim.get("statement"), "statement"),
                                "scope": claim.get("scope", "exact context")})
            else:
                require(set(claim) == {"id"} and rows[key]["kind"] == "goal",
                        "existing premises must be referenced by ID only")
            needs.append(key)
        changes.append({"id": "route-" + digest([target, sorted(needs), rule])[:20] + "@1",
                        "kind": "route", "name": rule, "head": target,
                        "ctx": state["ctx"], "needs": needs, "rule": rule})
    if changes:
        graph(list(rows.values()) + changes, state["ctx"], target)
    return changes


def initial(event):
    spec = event["spec"]
    return {"spec": spec, "started": event["ts"], "ctx": spec["context"],
            "head": spec["goal"], "rows": {r["id"]: dict(r) for r in spec["snapshot"]},
            "history": [], "events": [], "quarantine": [], "tasks": [], "changes": set(),
            "blocked": set(), "seen": set(), "source_keys": set(), "stale": 0, "tokens": 0, "unknown_tokens": 0,
            "pending": None, "cancelled": False, "failures": 0, "waiting": False, "uncertain": False,
            "human_direction": None, "controls": []}


def replay(events):
    s = initial(events[0])
    for entry in events[1:]:
        advance(s, entry)
    return s


def advance(s, entry):
    """The same transition applies to new events and durable recovery."""
    op = entry["op"]
    if op == "dispatch":
        require(not s["pending"], "overlapping dispatches")
        s["pending"] = entry["task"]
        s["tasks"].append({k: entry["task"][k] for k in
                           ("action_id", "target", "input_digest", "method", "route")})
    elif op == "reconcile":
        s["uncertain"] = False
        if s["pending"]:
            apply_observation(s, entry)
    elif op == "automate":
        cycle.enable(s, entry)
    elif op == "reopen":
        if s.get("automation"):
            s["automation"].update(phase="research", candidate_step=None, critique_step=None, repairs=0)
        s["waiting"] = False
        s["human_direction"] = entry["reason"]
    elif op == "cancel":
        s["cancelled"] = True
    elif op == "changed":
        s["changes"].add(entry["node"])
    elif op == "link":
        s["rows"][entry["node"]]["wiki_goal"] = entry["wiki_goal"]
    elif op == "quarantine":
        s["quarantine"].append(entry)
    elif op == "observe":
        apply_observation(s, entry)
    else:
        raise ValueError("unknown journal operation")
    if op in ("reconcile", "reopen", "changed", "link", "cancel", "automate"):
        s["controls"].append(entry)


def apply_observation(s, entry):
    task, reply = s["pending"], entry["reply"]
    require(task and entry["action_id"] == task["action_id"], "unmatched observation")
    s["pending"] = None
    s["human_direction"] = None
    target = task["target"]
    kind = reply["type"]
    detail = reply.get("detail", "")
    failure = kind in ("tool_failure", "input_invalid")
    scientific = not failure and kind != "no_progress"
    artifact = reply.get("artifact", {})
    report = artifact.get("report")
    probe_input = (report.get("input_sha256") if (task["source"].startswith("check:") or task["source"] == "auto-worker")
                   and isinstance(report, dict) else None)
    fingerprint = digest([task["goal_digest"], kind, task["route"] if kind == "route_blocked" else None,
                          canonical(detail), reply.get("revision_statement"), reply.get("subgoals"),
                          probe_input])
    if kind == "review":
        fingerprint = digest([fingerprint, s["automation"]["candidate_step"], reply["verdict"]])
    # A stable evidence locator (e.g. a page plus equation number) survives
    # paraphrase. A probe script alone is not a locator: bind its input too.
    ref = reply.get("source_ref")
    if probe_input and scientific:
        ref = digest([ref, probe_input, artifact.get("status")])
    locator = (task["goal_digest"], kind, task["route"], ref)
    novel = scientific and fingerprint not in s["seen"] and (not ref or locator not in s["source_keys"])
    if scientific and ref:
        s["source_keys"].add(locator)
    if novel:
        s["seen"].add(fingerprint)
    s["stale"] = 0 if novel else s["stale"] + 1
    s["failures"] = s["failures"] + 1 if failure else 0
    s["uncertain"] = kind == "tool_failure" and reply.get("uncertain") is True
    cost = entry["cost"]
    s["tokens"] += cost.get("tokens") or 0
    s["unknown_tokens"] += int(cost.get("tokens") is None)
    s["history"].append(reply)
    event = {k: entry[k] for k in ("event_id", "action_id", "ts", "cost", "source", "output_digest")}
    event.update(target=target, route=task["route"], method=task["method"], type=kind,
                 input_digest=task["input_digest"], goal_digest=task["goal_digest"],
                 versions=task.get("versions", {}),
                 head_digest=task.get("head_digest", task["goal_digest"]),
                 novel=novel, detail=detail, source_ref=reply.get("source_ref") or entry["source"],
                 classification={"tool_failure": "execution_failure", "input_invalid": "input_invalid",
                                 "negative_finding": "negative_finding", "route_blocked": "negative_finding",
                                 "counterexample_candidate": "negative_finding",
                                 "observation": "check_completed"}.get(kind, kind),
                 stale_count=s["stale"], pivot=iteration_log.pivot_for(s["stale"]))
    if "route_path" in task:
        event["route_path"] = task["route_path"]
    if "artifact" in reply:
        event["artifact"] = reply["artifact"]
    s["events"].append(event)
    if not novel:
        if kind == "no_progress" and s.get("automation"):
            cycle.advance(s, event, reply)
        return
    if kind == "route_blocked":
        s["blocked"].add(reply["route"])
    if kind in ("counterexample_candidate", "proof_candidate"):
        eid = "finding-" + fingerprint[:24] + "@1"
        require(eid not in s["rows"], "duplicate evidence ID")
        s["rows"][eid] = {"id": eid, "kind": "evidence", "ctx": s["ctx"], "name": kind,
                          "target": target, "stage": "candidate", "sign": "-" if kind == "counterexample_candidate" else "+",
                          "detail": detail, "source_ref": event["source_ref"], "event_id": event["event_id"],
                          "input_digest": task["input_digest"], "output_digest": entry["output_digest"]}
        event["evidence"] = eid
        s["waiting"] = kind == "proof_candidate" and target == s["head"]
    for row in entry["created"]:
        s["rows"][row["id"]] = row
        if row["kind"] == "goal" and "derived_from" in row:
            old = target
            if old == s["head"]:
                s["head"] = row["id"]
            else:
                # A changed premise cannot silently replace the original obligation.
                s["blocked"].add(task["route"])
            event["revision"] = row["id"]
    if s.get("automation"):
        cycle.advance(s, event, reply)


def recall(db, journal, spec):
    """Only exact target + context + route bindings can influence future priorities."""
    if not spec["memory"]:
        return [], []
    rows = {r["id"]: r for r in spec["snapshot"]}
    goal = spec["goal"]
    key = signature(rows[spec["context"]], rows[goal])
    prior, omitted = [], []
    # A run can revise the root, never replace its namespace or context.
    # Filter on its checked opening row before loading replies or replaying it.
    for run, first in journal.starts(db):
        if first is None:
            omitted.append(run)
            continue
        seed = first["spec"]
        if (seed["context"] != spec["context"] or
                seed["goal"].rsplit("@", 1)[0] != goal.rsplit("@", 1)[0] or
                rows[spec["context"]] not in seed["snapshot"]):
            continue
        try:
            entries = journal.read(db, run)
        except (ValueError, KeyError):
            omitted.append(run)
            continue
        other = replay(entries)
        for event in other["events"]:
            if event["head_digest"] != key:
                continue
            rid = event["route"]
            if rid and (rid not in rows or rows[rid] != other["rows"][rid] or any(
                    rows[p] != other["rows"][p] for p in rows[rid]["needs"])):
                continue
            prior.append({"ref": run + "/" + event["event_id"], "type": event["type"],
                          "route": rid, "method": event["method"], "detail": event["detail"][:480],
                          "truncated": len(event["detail"]) > 480})
    prior.sort(key=lambda r: r["ref"])
    return prior[:50], omitted + [r["ref"] for i, r in enumerate(prior) if i >= 50 or r["truncated"]]


def budget(s):
    spec = s["spec"]
    seconds = spec.get("seconds")
    return {"steps_left": spec["max_steps"] - len(s["tasks"]),
            "seconds_left": None if seconds is None else max(0, s["started"] + seconds - time.time()),
            "tokens_left": None if spec.get("tokens") is None else max(0, spec["tokens"] - s["tokens"]),
            "unknown_token_costs": s["unknown_tokens"], "tokens_used": s["tokens"]}


def iso(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def literature(root, rows):
    """Reopen exact historical objects read-only. Never treat a citation as a proof."""
    hits = []
    for row in rows.values():
        for pin in row.get("references", []):
            from tools.math_rag import KnowledgeStore
            hit = dict(target=row["id"], reference=pin, current=False, proof_verdict=None)
            try:
                with KnowledgeStore(root / ".aris/knowledge/math_kb.sqlite", read_only=True) as db:
                    obj = db.get(pin)
                original = obj["statement"]["original"]
                hit.update(source=obj["source"], excerpt=original[:1200], truncated=len(original)>1200,
                           current=obj["verification"]["source_checked"], status=obj["source_status"])
            except (KeyError, OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
                hit["status"] = "unavailable: " + type(exc).__name__
            hits.append(hit)
    return hits


def live_sources(root, s):
    """Receipt and source freshness must never be cached across dispatches."""
    rows = s["rows"]
    linked = {}
    for key, row in rows.items():
        if row["kind"] == "goal" and row.get("wiki_goal"):
            from .proof import review
            linked[key] = review(root, rows[s["ctx"]], row)
    refs = literature(root, rows)
    return linked, refs, digest([refs, linked])


def plan(root, s):
    rows, ctx, head = s["rows"], s["ctx"], s["head"]
    goals = {k: r for k, r in rows.items() if r["kind"] == "goal"}
    evidence, paths = defaultdict(list), defaultdict(list)
    for k, r in sorted(rows.items()):
        if r["kind"] == "evidence" and r["stage"] != "withdrawn":
            evidence[r["target"]].append(k)
        if r["kind"] == "route" and not r.get("archived"):
            paths[r["head"]].append(k)
    changed = set(s["changes"])
    linked, references_external, source_state = live_sources(root, s)
    invalid = {key for key, hit in linked.items() if not hit or not hit.get("reusable")}
    invalid.update(k for k, g in goals.items() if g.get("status") == "retracted" or g.get("superseded_by"))
    for ref in references_external:
        if not ref["current"] or ref.get("truncated"):
            if ref["target"] == ctx:
                invalid.update(goals)
            elif ref["target"] in goals:
                invalid.add(ref["target"])
    # Rows are append-only in this reducer. Wiki links are checked above
    # on every read. Cache only topology, never approval or live evidence.
    key = (len(rows), head, frozenset(changed | invalid))
    if s.get("_graph_key") != key:
        s["_impact"] = routes.inspect(rows, ctx, head, changed | invalid, len(rows))
        s["_graph_key"] = key
    affected = s["_impact"]
    auto = s.get("automation")
    screened = {s["events"][item["candidate_step"]-1]["event_id"] for item in auto["completed"]} if auto else set()
    conflict, disproved, material = set(), set(), set()
    for key, ids in evidence.items():
        signs = {rows[e]["sign"] for e in ids if rows[e]["stage"] == "reviewed" and e not in changed}
        if len(signs) > 1:
            conflict.add(key)
        if "-" in signs:
            disproved.add(key)
        if any(rows[e]["sign"] == "+" and e not in changed and
               (not auto or rows[e]["stage"] == "reviewed" or rows[e].get("event_id") in screened)
               for e in ids):
            material.add(key)
    material.update(k for k in linked if k not in invalid)
    unusable = invalid | disproved | (changed & goals.keys())
    if ctx in changed:
        unusable.update(goals)
    for eid in changed:
        if rows[eid]["kind"] == "evidence" and rows[eid]["target"] not in material:
            unusable.add(rows[eid]["target"])

    # Open leaves are researchable but not proved. A cycle with no independent
    # root is not even a viable path for bottom-up assembly of a proof.
    def viable_without(skip=frozenset()):
        viable = {g for g in goals if not paths[g] and g not in skip} - unusable
        while True:
            added = {g for g in paths if g not in skip and g not in unusable and g not in viable
                     and any(not (rid in s["blocked"] or rid in changed)
                             and set(rows[rid]["needs"]) <= viable for rid in paths[g])}
            if not added:
                return viable
            viable.update(added)

    viable = viable_without()
    without_head = viable_without({head}) if paths[head] and affected["cycle_in_possible_routes"] else viable
    available = [rid for rid in paths[head] if head not in unusable and rid not in changed
                 and rid not in s["blocked"] and set(rows[rid]["needs"]) <= without_head]
    impacted = [p["id"] for p in affected["routes"] if p["changed_dependency"]]
    references = s["spec"]["prior"]
    avoid = {rec["route"] for rec in references if rec["type"] in ("gap", "route_blocked", "no_progress")}
    pivot = iteration_log.pivot_for(s["stale"])
    counts = Counter(rid for rs in paths.values() for rid in rs for rid in rows[rid]["needs"])
    last = s["tasks"][-1] if s["tasks"] else {}
    def priority(rid):
        missing = [g for g in rows[rid]["needs"] if g not in material]
        return (rid in avoid, len(missing), -sum(counts[g] for g in missing), rid)
    ranked = sorted(available, key=priority)
    if pivot == "structural" and len(ranked) > 1 and ranked[0] == last.get("route"):
        ranked.append(ranked.pop(0))
    route = ranked[0] if ranked else None
    target, method, reason = head, "falsify", "try an inexpensive falsification before constructing a proof"
    route_path = []
    if route:
        rid = route
        visited = {head}
        while rid:
            route_path.append(rid)
            route = rid  # The executor can only block/repair the edge it actually worked on.
            method, reason = "check_rule", "premise material exists; check the implication itself"
            missing = [k for k in rows[rid]["needs"] if k not in material and k not in visited]
            if not missing:
                break
            target = min(missing, key=lambda k: (-counts[k], k))
            visited.add(target)
            method, reason = "derive", "work on the most shared unresolved premise"
            # An apparent child can itself depend transitively on a visited
            # ancestor. Recompute the least fixed point only for cyclic graphs.
            usable = viable_without(visited) if paths[target] and affected["cycle_in_possible_routes"] else viable
            rid = next((p for p in sorted(paths[target], key=priority) if p not in changed
                        and p not in s["blocked"] and set(rows[p]["needs"]) <= usable), None)
    elif head in unusable or impacted:
        method, reason = "recheck", "recheck challenged or stale inputs before relying on this conclusion"
    elif paths[head]:
        method, reason = "decompose", "no viable recorded route; find independent premises"
    elif s["events"] and s["events"][-1].get("direction") == head:
        method, reason = "falsify", "check the new question independently of the previous result"
    elif s["events"] or references:
        method, reason = "derive", "use the previous result to construct a scoped candidate"
        if s["events"] and s["events"][-1]["type"] in ("gap", "counterexample_candidate") and (
                not s["events"][-1].get("revision")):
            method, reason = "decompose", "isolate the failed implication or weaken its assumptions"
        elif references and not s["events"]:
            reason = "consult earlier checks for this exact goal before repeating an attempt"
    if s["events"] and s["events"][-1]["target"] == target and (
            s["events"][-1]["type"] == "negative_finding"):
        method, reason = "recheck", "verify witness, domain and hypotheses exactly before deriving or revising"
    if pivot == "structural":
        method = "alternate" if last.get("method") == "decompose" else "decompose"
        reason = "stalled; change route or split the proof into independently testable premises"
    allowed = s["spec"]["methods"]
    if method not in allowed:
        method = next((m for m in allowed if m != last.get("method")), allowed[0])
        reason = "choose a permitted method after applying run policy"
    report = {}
    recheck = set(affected["direct_recheck"] + affected["downstream_recheck"])
    for k, g in goals.items():
        evs = [rows[e] for e in evidence[k]]
        report[k] = {"statement": g["statement"], "derived_from": g.get("derived_from", []),
                     "digest": signature(rows[ctx], g), "proof_verdict": None,
                     "challenge_count": sum(e["stage"] == "candidate" and e["sign"] == "-" for e in evs),
                     "candidate_proof_count": sum(e["stage"] == "candidate" and e["sign"] == "+" for e in evs),
                     "evidence": evidence[k], "review_due": k in recheck,
                     "wiki": linked.get(k)}
    b = budget(s)
    reasons = []
    if s["cancelled"]:
        reasons.append("cancelled")
    if head in conflict or (affected["upstream_conflicts"] and not available):
        reasons.append("conflict")
    for key, info in report.items():
        info["reusable"] = bool((info["wiki"] or {}).get("reusable") and key in viable
                                and key not in unusable and not s["spec"]["omitted"])
    if report[head]["reusable"]:
        reasons.append("review_on_file")
    elif s["waiting"]:
        reasons.append("audit_required")
    if auto and auto["phase"] in cycle.PHASE_ACTIONS:
        candidate = s["events"][auto["candidate_step"]-1]
        if (candidate["target"] in unusable or candidate["target"] in recheck or
                candidate.get("evidence") in changed or candidate.get("route") in changed):
            reasons.append("stale_candidate")
    if auto and auto["phase"] == "blocked":
        reasons.append("repair_limit")
    if pivot == "human" and not s["human_direction"]:
        reasons.append("stalled")
    if s["uncertain"]:
        reasons.append("unknown_execution")
    if s["failures"] >= s["spec"]["max_failures"] and not s["human_direction"]:
        reasons.append("retry_limit")
    if b["steps_left"] <= 0 and not s["pending"]:
        reasons.append("step_limit")
    if b["seconds_left"] == 0:
        reasons.append("deadline")
    if b["tokens_left"] is not None and (not b["tokens_left"] or b["unknown_token_costs"]):
        reasons.append("token_limit" if not b["tokens_left"] else "unmetered")
    if s["pending"]:
        reasons.append("reconcile_pending")
    first = reasons[0] if reasons else None
    status = ("CANCELLED" if first == "cancelled" else
              "REVIEWED" if first == "review_on_file" else
              "WAIT_REVIEW" if first in ("conflict", "audit_required") else
              "WAIT_HUMAN" if first in ("stalled", "retry_limit", "unknown_execution", "reconcile_pending", "repair_limit", "stale_candidate") else
              "BUDGET" if first else "RUNNING")
    advice = {"target": target, "route": route, "route_path": route_path, "method": method, "reason": reason,
              "ranking": ranked, "excluded": sorted(set(paths[head])-set(available)),
              "unresolved": sorted(g for g in (rows[route]["needs"] if route else []) if g not in material)}
    return {"status": status, "stop_reason": first, "stop_reasons": reasons,
            "active_goal": head, "context": ctx, "goals": report, "proof_verdict": None,
            "current_reuse": report[head]["reusable"], "references": references_external,
            "source_state": source_state,
            "steps": len(s["events"]), "findings": len(s["seen"]), "stale_count": s["stale"],
            "pivot": pivot, "dispatch_targets": [t["target"] for t in s["tasks"]],
            "dispatches": s["tasks"],
            "available_routes": sorted(available), "next_route": route,
            "blocked_routes": sorted(s["blocked"]), "affected_routes": sorted(impacted),
            "downstream_recheck": affected["downstream_recheck"],
            "invalidated_goals": sorted((set(affected["downstream_recheck"]) | invalid) - viable),
            "cycle_example": affected["cycle_example"], "conflict": head in conflict,
            "visible_evidence": sorted(evidence[head]), "events": s["events"], "history": s["history"],
            "pending": s["pending"], "quarantine": s["quarantine"], "budget": b,
            "controls": s["controls"], "human_direction": s["human_direction"],
            "memory_used": [rec["ref"] for rec in references], "omitted": s["spec"]["omitted"],
            **({"automation": auto} if auto else {}),
            "next_action": cycle.action(s, advice) if status == "RUNNING" else None}
