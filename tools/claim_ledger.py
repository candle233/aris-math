"""Versioned review receipts shared by W7, the Wiki and the ARIS-Math inspector."""
from __future__ import annotations

import hashlib
import json
import os
import re
import runpy
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

# The analysis skill remains usable by itself. Load the same engine from the
# owning checkout, including when .aris/tools is a symlink to that checkout.
_ENGINE = Path(__file__).resolve().parents[1] / "skills/aris-analysis/scripts/routes.py"
# Keep Python bytecode caches out of the installable skill directory.
routes = SimpleNamespace(**runpy.run_path(str(_ENGINE)))

CTX = "WIKI@1"
REVIEWED = {"verified", "refuted"}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def location(path, root):
    # The run directory can sit on another drive on Windows.
    if path.drive.lower() != root.drive.lower():
        return str(path)
    return os.path.relpath(path, root)


def atomic(path, text):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(text.encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _receipt(path, goal, rows):
    """Bind a single review to its exact goal, scope, route and original artifacts."""
    content = path.read_bytes()
    audit = json.loads(content.decode("utf-8-sig"), object_pairs_hook=routes.unique_keys)
    info = {}
    if isinstance(audit, dict) and ("audit_skill" in audit or path.name == "PROOF_AUDIT.json"):
        if __package__:
            from .math_loop.proof import audit_claim
        else:
            from math_loop.proof import audit_claim
        audit, info = audit_claim(path.resolve(), audit)
    elif isinstance(audit, dict):
        require(not any(k in audit for k in ("acceptance_status", "review_independence",
                                             "reviewer_model", "details", "verdict", "math_loop")),
                "review metadata requires a proof-checker artifact")
    require(isinstance(audit, dict) and audit.get("target") == goal["id"]
            and all(audit.get(k) == goal[k] for k in ("statement", "scope", "status")),
            "review must match target@version, statement, scope and status")
    if goal["status"] == "unproven":
        require(info, "unproven review requires a proof-checker artifact")
        items = [{"name": "review", "needs": [], "trace": audit.get("trace")}]
    elif goal["status"] == "refuted":
        require(not audit.get("routes"), "refutation must target the claim itself")
        items = [{"name": "counterexample", "needs": [], "trace": audit.get("counterexample")}]
    else:
        items = audit.get("routes")
        require(not audit.get("counterexample"), "conflicting evidence needs review")
    require(isinstance(items, list) and items, "no reviewed routes")
    seen = set()
    for item in items:
        require(isinstance(item, dict), "invalid route")
        name = item.get("name")
        needs = item.get("needs")
        trace = item.get("trace")
        require(isinstance(name, str) and name.strip() and name not in seen,
                "each reviewed route needs a unique name")
        seen.add(name)
        require(isinstance(needs, list) and all(
            isinstance(k, str) and rows.get(k, {}).get("kind") == "goal"
            and not rows[k].get("placeholder") and rows[k].get("statement")
            and rows[k].get("scope") for k in needs)
            and len(set(needs)) == len(needs), "unknown, unscoped or duplicate versioned premise")
        require(isinstance(trace, str) and trace.strip(), "missing evidence trace")
        item["trace"] = (path.parent / trace).resolve()
        require(item["trace"] != path, "review receipt cannot serve as its own trace")
    return digest(content), items, info


def _latest(rows):
    current = {}
    for key, row in rows.items():
        if row["kind"] == "goal":
            slug, version = key.rsplit("@", 1)
            if slug not in current or int(version) > int(current[slug].rsplit("@", 1)[1]):
                current[slug] = key
    return current


class Ledger:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.path = self.root / "graph" / "claims.jsonl"
        self.queue = self.path.with_name("legacy-claims.json")
        if self.path.exists():
            with self.path.open(encoding="utf-8-sig") as f:
                self.rows = routes.load(f)
            require(CTX in self.rows and all(r["ctx"] == CTX for r in self.rows.values()),
                    "missing or mixed Wiki context")
        else:
            self.rows = {CTX: {"id": CTX, "ctx": CTX, "kind": "context",
                               "name": "Research Wiki", "logic": "claim-specific",
                               "assumptions": ["See each goal's exact scope"]}}
        self.latest = _latest(self.rows)
        if self.latest:
            routes.inspect(self.rows, CTX, next(iter(self.latest.values())), [], 1)

    @staticmethod
    def _queue_content(claims):
        # A separately checksummed, disposable index. No legacy page or verdict
        # is changed or made eligible by installing the index.
        data = json.dumps(claims, ensure_ascii=False, sort_keys=True).encode()
        return {"schema": "aris.legacy-claims/1", "claims": claims, "sha256": digest(data)}

    def _read_queue(self):
        require(not self.queue.is_symlink(), "legacy review queue cannot be a symlink")
        if not self.queue.exists():
            return None
        saved = json.loads(self.queue.read_text(encoding="utf-8"), object_pairs_hook=routes.unique_keys)
        require(isinstance(saved, dict) and isinstance(saved.get("claims"), dict)
                and saved == self._queue_content(saved["claims"]),
                "unrecognized or modified queue; preserve and inspect manually")
        return saved["claims"]

    def migrate(self, *, apply=False, rollback=False):
        """Sidecar-only migration. Refuse to overwrite a divergent queue."""
        pages = self.root / "claims"
        require(pages.is_dir() and self.path.parent.is_dir(), "not an initialized Wiki")
        require(not (apply and rollback), "choose one migration mode")
        existing = self._read_queue()
        if rollback:
            if existing is not None:
                self.queue.unlink()
            return {"mode": "rollback", "changed": existing is not None, "claims": existing or {}}
        claims, skipped = {}, {}
        for page in sorted(pages.glob("*.md")):
            if page.stem in self.latest:
                continue
            if page.is_symlink() or not page.is_file():
                skipped[page.name] = "not a regular claim page"
                continue
            content = page.read_bytes()
            try:
                lines = content.decode("utf-8-sig").splitlines()
            except UnicodeError:
                skipped[page.name] = "unknown encoding"
                continue
            front = {}
            if lines and lines[0].strip() == "---" and "---" in lines[1:]:
                for line in lines[1:lines.index("---", 1)]:
                    k, _, v = line.partition(":")
                    front[k.strip()] = v.strip().strip("\"'")
            key = front.get("goal", page.stem + "@" + front.get("version", "1"))
            if not routes.ID.fullmatch(key) or key.rsplit("@", 1)[0] != page.stem or key in self.rows:
                skipped[page.name] = "ambiguous claim version"
                continue
            history = front.get("status", "unknown")
            claims[key] = {"page_sha256": digest(content), "current": "review_required",
                           "history": history if re.fullmatch(r"[a-z-]{1,48}", history) else "unknown"}
        changed = False
        if apply:
            require(existing is None or existing == claims,
                    "legacy queue differs; preview and roll back the old queue first")
            if claims and existing is None:
                atomic(self.queue, json.dumps(self._queue_content(claims), ensure_ascii=False, indent=2) + "\n")
                changed = True
        return {"mode": "apply" if apply else "preview", "changed": changed, "claims": claims,
                "skipped": skipped, "path": location(self.queue, self.root)}

    def legacy_report(self, goal):
        claims = self._read_queue() or {}
        key = goal if "@" in goal else next((k for k in claims if k.rsplit("@", 1)[0] == goal), None)
        if not key or key not in claims or not routes.ID.fullmatch(key):
            return None
        page = self.root / "claims" / (key.rsplit("@", 1)[0] + ".md")
        intact = page.is_file() and not page.is_symlink() and digest(page.read_bytes()) == claims[key]["page_sha256"]
        return {"id": key, "history": claims[key]["history"], "current": "review_required",
                "reason": "legacy claim without versioned receipt" if intact else "legacy page changed or missing",
                "reusable": False, "acceptance_status": "unavailable", "provisional": False,
                "sources": [], "witness": None, "counterexamples": [], "premises": {},
                "routes": [], "proof_verdict": None}

    def prepare(self, slug, name, version, status, statement, scope, provenance, evidence, depends_on):
        """Validate completely before replacing any page or index."""
        previous = self.latest.get(slug)
        previous_version = int(previous.split("@")[-1]) if previous else 1
        version = previous_version if version is None else version
        require(type(version) is int and version >= previous_version, "cannot replace an older version")
        key = f"{slug}@{version}"
        require(routes.ID.fullmatch(key), "invalid claim id or version")
        old = self.rows.get(key)
        require(not old or old["kind"] == "goal", "reserved identifier")
        statement, scope = statement.strip(), scope.strip()
        review_note = status == "unproven" and Path(provenance).name == "PROOF_AUDIT.json"
        if status in REVIEWED or review_note:
            require(statement and scope and provenance.strip(),
                    "verified/refuted requires a statement, explicit scope and JSON review receipt")
        placeholder = not statement and (not old or old.get("placeholder", False))
        if old:
            statement = statement or old["statement"]
            scope = scope or old["scope"]
            require((old.get("placeholder") or statement == old["statement"])
                    and (not old["scope"] or scope == old["scope"]),
                    "statement or scope changed: increment --version and review separately")
        if previous and previous != key:
            self.rows[previous]["superseded_by"] = key
        goal = {"id": key, "kind": "goal", "ctx": CTX, "name": name, "status": status,
                "placeholder": placeholder,
                "statement": statement or name, "scope": scope,
                "derived_from": old["derived_from"] if old else ([previous] if previous else [])}
        if status in ("drafted", "unproven", "sound-modulo-imports"):
            # Forward references are useful while designing a proof. They never
            # become reviewed routes just because the premises later close.
            goal["obligations"] = []
            for premise in depends_on or ():
                slug_or_id = premise.split(":")[-1]
                goal["obligations"].append(self.latest.get(slug_or_id, slug_or_id))
        self.rows[key] = goal
        self.latest[slug] = key
        # Retain the earlier verdict, sources and route definitions for inspection.
        former = [r for r in self.rows.values() if r["kind"] == "evidence"
                  and r["target"] == key and (r["stage"] == "reviewed"
                  or (r["stage"] == "candidate" and r.get("audit")))]
        for row in former:
            row["stage"] = "withdrawn"
            if "route" in row:
                self.rows[row["route"]]["archived"] = True
        needs = set()
        if status in REVIEWED or review_note:
            receipt = Path(provenance).resolve()
            try:
                receipt_hash, items, audit = _receipt(receipt, goal, self.rows)
                if audit:
                    goal.update(binding_sha256=audit["binding_sha256"], context_sha256=audit["context_sha256"])
                    require(not (audit["acceptance_status"] == "provisional" and old
                                 and old.get("status") in REVIEWED),
                            "provisional review cannot supersede an accepted review")
                if old and old.get("binding_sha256"):
                    require(old["binding_sha256"] == goal.get("binding_sha256"),
                            "proof context changed: increment --version and review separately")
                stage = "candidate" if review_note else "reviewed"
                require(not any(e["kind"] == "evidence" and e["target"] == key
                                and e.get("receipt_sha256") == receipt_hash and e not in former
                                for e in self.rows.values()),
                        "receipt has been withdrawn: provide a new review")
                for item in items:
                    trace = item["trace"]
                    content = trace.read_bytes()
                    require(content.strip(), f"empty evidence file: {trace}")
                    # Replaying an unchanged receipt must not grow the ledger
                    # or silently approve changed evidence under the same review.
                    existing = next((r for r in former if r["receipt_sha256"] == receipt_hash
                                     and r["name"] == item["name"]), None)
                    if existing:
                        require(existing["receipt"] == location(receipt, self.root)
                                and existing["trace_sha256"] == digest(content),
                                "evidence changed: provide a new review")
                        existing["stage"] = stage
                        if "route" in existing:
                            self.rows[existing["route"]].pop("archived", None)
                        needs.update(p.split("@")[0] for p in item["needs"])
                        continue
                    number = len(self.rows)
                    while f"E{number}@1" in self.rows or f"R{number}@1" in self.rows:
                        number += 1
                    ev_id = f"E{number}@1"
                    ev = {"id": ev_id, "ctx": CTX, "kind": "evidence", "name": item["name"],
                          "target": key, "sign": "-" if status == "refuted" else "+",
                          "stage": stage, "detail": evidence or item["name"],
                          "receipt": location(receipt, self.root), "receipt_sha256": receipt_hash,
                          "trace": location(trace, self.root), "trace_sha256": digest(content)}
                    if audit:
                        ev["audit"] = audit
                    if status == "verified":
                        rid = f"R{number}@1"
                        ev["route"] = rid
                        self.rows[rid] = {"id": rid, "ctx": CTX, "kind": "route", "name": item["name"],
                                          "head": key, "needs": item["needs"], "direct": not item["needs"]}
                        needs.update(p.split("@")[0] for p in item["needs"])
                    self.rows[ev_id] = ev
            except (OSError, ValueError, TypeError, RecursionError) as exc:
                raise RuntimeError(f"cannot validate review receipt: {exc}") from exc
            if depends_on and status == "verified":
                require({p.split(":")[-1] for p in depends_on} == needs,
                        "depends_on disagrees with reviewed routes")
        elif old and old.get("binding_sha256"):
            # Withdrawals must not let a later review silently rebind the same version.
            goal.update(binding_sha256=old["binding_sha256"], context_sha256=old["context_sha256"])
        # Generic edges persist across versions. Only earlier audited edges
        # and the current receipt's union have known route assignments.
        prior = self.rows[previous] if previous and previous != key else (old or {})
        goal["known_edges"] = sorted(set(prior.get("known_edges", [])) |
                                     {"claim:" + n for n in needs})
        routes.inspect(self.rows, CTX, key, [], 1)
        return goal, sorted(needs) or depends_on

    def save(self, goal, page, rendered):
        goal["page_sha256"] = digest(rendered.encode())
        snapshot = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in self.rows.values())
        # A crash between replacements leaves a page hash mismatch, never a false pass.
        atomic(page, rendered)
        atomic(self.path, snapshot)

    def evaluate(self, edges, changes=()):
        """Recheck files on every read. Stale traces disable only the relevant routes."""
        blocked = {key: "incomplete Wiki dependency graph" for key, row in self.rows.items()
                   if row.get("truncated") or self.rows[CTX].get("truncated")}
        for key, row in self.rows.items():
            if row["kind"] != "goal":
                continue
            slug = key.split("@")[0]
            if self.latest[slug] != key:
                blocked[key] = "superseded by " + self.latest[slug]
                continue
            page = self.root / "claims" / (slug + ".md")
            if not page.is_file() or digest(page.read_bytes()) != row.get("page_sha256"):
                blocked[key] = "claim page missing or changed"
        sources = defaultdict(list)
        recorded_names = defaultdict(Counter)
        for ev in self.rows.values():
            if ev["kind"] == "evidence":
                handle = (ev["target"], ev.get("receipt"), ev.get("receipt_sha256"))
                recorded_names[handle][ev["name"]] += 1
        receipts = {}
        for key, ev in self.rows.items():
            if ev["kind"] != "evidence":
                continue
            sources[ev["target"]].append(ev)
            if ev["stage"] != "reviewed" and not (ev["stage"] == "candidate" and ev.get("audit")):
                continue
            goal = self.rows[ev["target"]]
            try:
                handle = (ev["target"], ev["receipt"], ev["receipt_sha256"])
                if handle not in receipts:
                    checked = _receipt(self.root / ev["receipt"], goal, self.rows)
                    # A JSONL file can end on a valid line yet omit another
                    # complete route and evidence pair. Use the pinned receipt
                    # as the denominator before trusting any surviving route.
                    require(Counter(item["name"] for item in checked[1]) == recorded_names[handle],
                            "incomplete Wiki receipt coverage")
                    receipts[handle] = checked
                receipt_hash, items, audit = receipts[handle]
                require(receipt_hash == ev["receipt_sha256"], "review receipt changed")
                require(audit == ev.get("audit", {}) and
                        all(audit.get(k) == goal.get(k) for k in ("binding_sha256", "context_sha256")),
                        "proof-checker handoff changed")
                item = next((i for i in items if i["name"] == ev["name"]), None)
                require(item and item["trace"] == (self.root / ev["trace"]).resolve(),
                        "trace binding changed")
                if ev["stage"] == "candidate":
                    require(goal["status"] == "unproven", "candidate cannot authorize a proof")
                elif ev["sign"] == "+":
                    route = self.rows[ev["route"]]
                    require(goal["status"] == "verified" and route["name"] == item["name"]
                            and route["needs"] == item["needs"], "reviewed premises changed")
                    if audit:
                        require(all(self.rows[p].get("context_sha256") == audit["context_sha256"]
                                    for p in route["needs"]), "unbound or cross-context premise")
                else:
                    require(goal["status"] == "refuted", "counterexample target changed")
                require(digest(item["trace"].read_bytes()) == ev["trace_sha256"], "trace changed")
            except (OSError, KeyError, RuntimeError, TypeError, ValueError, RecursionError) as exc:
                blocked[key] = str(exc)
        # A newly hand-added dependency has not been assigned to an audited route.
        recorded = defaultdict(set)
        for edge in edges:
            if edge is None:
                blocked.update({key: "incomplete Wiki dependency graph" for key in self.latest.values()})
                continue
            if edge["type"] != "depends_on" or not edge["from"].startswith("claim:"):
                continue
            head = self.latest.get(edge["from"][6:])
            recorded[head].add(edge["to"])
            if head and self.rows[head]["status"] == "verified" and edge["to"] not in self.rows[head].get("known_edges", []):
                blocked[head] = "unreviewed dependency: " + edge["to"]
        for row in self.rows.values():
            if row["kind"] == "route" and not row.get("archived"):
                if any("claim:" + sub.rsplit("@", 1)[0] not in recorded[row["head"]] for sub in row["needs"]):
                    blocked[row["id"]] = "missing Wiki dependency edge"
        result = routes.grounding(self.rows, CTX, changes, blocked)
        for key, state in result.items():
            row = self.rows[key]
            state.update(id=key, history=row["status"], reusable=state.pop("grounded"),
                         statement=row["statement"], scope=row["scope"], derived_from=row["derived_from"],
                         obligations=row.get("obligations", []))
            for route in state["routes"]:
                route["reusable"] = route.pop("grounded")
                route["unresolved"] = {g: blocked.get(g) or result[g]["reason"] for g in route["unresolved"]}
            state["sources"] = [
                {"id": ev["id"], "receipt": ev.get("receipt"), "trace": ev.get("trace"),
                 "receipt_sha256": ev.get("receipt_sha256"), "trace_sha256": ev.get("trace_sha256"),
                 "audit": ev.get("audit"),
                 "stage": ev["stage"], "sign": ev["sign"], "error": blocked.get(ev["id"])}
                for ev in sources[key]
            ]
            state["current"] = ("reusable" if state["reusable"] else
                                "refuted" if state["reason"] == "direct counterexample" else "review_required")
            state["binding_sha256"] = row.get("binding_sha256")
            state["acceptance_status"] = "unavailable"
            if state["binding_sha256"] and (state["reusable"] or state["current"] == "refuted"):
                state["acceptance_status"] = "accepted"
            elif state["reason"] == "unproven":
                for source in state["sources"]:
                    if source["stage"] == "candidate" and source["audit"] and not source["error"]:
                        state["acceptance_status"] = source["audit"]["acceptance_status"]
            state["provisional"] = state["acceptance_status"] == "provisional"
        return result

    def report(self, goal, edges, changes=(), scope=None, statement=None):
        key = self.latest.get(goal, goal)
        require(key in self.rows and self.rows[key]["kind"] == "goal", "missing versioned claim: " + goal)
        impact = routes.inspect(self.rows, CTX, key, changes, 20)
        states = self.evaluate(edges, changes)
        result = states[key]
        if ((scope is not None and scope.strip() != result["scope"]) or
                (statement is not None and statement.strip() != result["statement"])):
            result.update(reusable=False, current="review_required", witness=None,
                          acceptance_status="unavailable", provisional=False, counterexamples=[],
                          reason="requested statement or scope differs")
            for route in result["routes"]:
                route.update(reusable=False, reason=result["reason"])
        todo = [key]
        premises = {}
        while todo:
            for route in states[todo.pop()]["routes"]:
                for sub in route["needs"]:
                    if sub != key and sub not in premises:
                        premises[sub] = states[sub]
                        todo.append(sub)
        return dict(result, premises=premises, cycle_example=impact["cycle_example"], proof_verdict=None)
