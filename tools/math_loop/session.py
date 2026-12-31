"""Durable dispatch/observe protocol for opt-in mathematical research."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import math
from queue import Empty, Queue
import threading
import time
import uuid

from tools import run_state
from . import cycle, packet, planner
from .journal import Journal, atomic, digest, encode, require


class HostResult:
    """Keep acknowledgements separate from untrusted mathematical content."""
    def __init__(self, body):
        require(isinstance(body, dict) and isinstance(body.get("reply"), dict) and
                set(body) <= {"reply", "event_id", "tokens", "action_id", "input_digest", "context_digest",
                              "goal_digest", "source"}, "invalid host response")
        self.body = body


class Replay:
    """Finite offline executor. The scheduler sees only one result per dispatch."""
    source = "offline-replay"

    def __init__(self, replies):
        from collections import deque
        self.replies = deque(replies)
        self.tasks = []
        self.current = None

    def ticket(self):
        self.current = self.replies[0] if self.replies else None
        return self.current

    def __call__(self, task):
        self.tasks.append(task)
        return self.replies.popleft()["reply"]


def _event_id(value):
    require(isinstance(value, str) and value.strip() and not value.startswith("$")
            and len(value) <= 180, "invalid event ID")
    return value


def _detach(data):
    """The journal owns the live reduction. Return only detached public data."""
    return json.loads(encode(data))


def _metadata(event):
    # The unabridged detail and artifact are already in the corresponding reply.
    return {k: v for k, v in event.items() if k not in ("detail", "artifact")}


def _timed_call(backend, task, timeout):
    if timeout is None:
        return backend(task)
    result = Queue()

    def worker():
        try:
            result.put((True, backend(task)))
        except Exception as exc:
            result.put((False, exc))
    threading.Thread(target=worker, daemon=True).start()
    try:
        ok, value = result.get(timeout=timeout)
    except Empty:
        raise TimeoutError("executor deadline exceeded") from None
    if not ok:
        raise value
    return value


class Session:
    def __init__(self, root, run_id):
        self.journal = Journal(root, run_id)
        self.root = self.journal.root
        self.run_id = run_id
        self.folder = self.journal.path.parent / (run_id + ".math")

    def _checkpoint(self, stage):
        """Failure-injection seam for crash/recovery tests. No CLI bypass."""

    def _state(self, db):
        cache = self.journal.cache
        for entry in self.journal.tail(db, incremental=True):
            if entry["op"] == "start":
                require(not getattr(cache, "state", None), "duplicate run initialization")
                cache.state = planner.initial(entry)
            else:
                planner.advance(cache.state, entry)
        return cache.state

    def _existing(self, db, eid, payload, action_id=None):
        event = self.journal.lookup(db, eid)
        if event:
            require(event["request_digest"] == digest(payload) and
                    (action_id is None or event.get("action_id") == action_id),
                    "event ID conflict: " + eid)
        return event

    def _view(self, s):
        spec = s["spec"]
        view = planner.plan(self.root, s)
        view["pending"] = packet.expand(s, s["pending"])
        return dict(view, run_id=self.run_id, schema_version=1,
                    root_goal=spec["goal"], executor=spec["executor"], policy=spec["policy"],
                    max_steps=spec["max_steps"], source_digest=spec["source_digest"],
                    handoff=str(self.folder / "handoff.json"))

    def start(self, context, goal, snapshot, max_steps=6, *, seconds=None, tokens=None,
              methods=None, memory=True, max_failures=2, executor="codex", provisional_advances=True,
              w7=False, source=None):
        require(type(max_steps) is int and 1 <= max_steps <= 1000, "invalid step budget")
        require(type(max_failures) is int and 1 <= max_failures <= 20, "invalid retry cap")
        for value in (seconds, tokens):
            require(value is None or type(value) is int and value > 0, "invalid hard budget")
        require(all(type(value) is bool for value in (memory, provisional_advances, w7)), "invalid policy")
        methods = list(planner.METHODS) if methods is None else methods
        require(isinstance(methods, list) and methods and set(methods) <= set(planner.METHODS),
                "invalid action policy")
        rows = planner.graph(snapshot, context, goal)
        spec = dict(context=context, goal=goal, snapshot=[rows[k] for k in sorted(rows)],
                    source=source, executor=planner.text(executor, "executor"), methods=methods,
                    max_steps=max_steps, seconds=seconds, tokens=tokens, max_failures=max_failures,
                    memory=memory, policy=dict(provisional_advances=provisional_advances, w7=w7))
        spec["source_digest"] = digest(spec)
        with self.journal.transaction(write=True, create=True) as db:
            if db.execute("SELECT 1 FROM heads WHERE run=?", (self.run_id,)).fetchone():
                first = self.journal.lookup(db, "$start")
                require(first["spec"]["source_digest"] == spec["source_digest"],
                        "run already exists with different input or budget")
            else:
                files = [self.folder, self.journal.path.parent / f"{self.run_id}.json",
                         self.journal.path.parent / f"{self.run_id}.iterations.jsonl"]
                if w7:
                    files.append(self.root / "prompts" / self.run_id)
                require(not any(p.exists() for p in files), "run would overwrite prior records")
                spec["prior"], spec["omitted"] = planner.recall(db, self.journal, spec)
                self.journal.append(db, {"op": "start", "event_id": "$start", "spec": spec})
                self._checkpoint("before_commit")
        return self._finish(initial=True)

    def snapshot(self):
        with self.journal.transaction() as db:
            return _detach(list(self._state(db)["rows"].values()))

    def event(self, step):
        """Read a specific complete reply, including material left out of a task."""
        with self.journal.transaction() as db:
            s = self._state(db)
            index = int(step) - 1
            require(0 <= index < len(s["events"]), "unknown step")
            return _detach(dict(event=_metadata(s["events"][index]), reply=s["history"][index]))

    def status(self):
        with self.journal.transaction() as db:
            return _detach(self._view(self._state(db)))

    def resume(self):
        # Recovery repairs damaged views. Unknown dispatches stay parked.
        return self.export()

    def export(self):
        return self._finish(export=True)

    def _finish(self, *, export=False, initial=False, internal=False):
        with self.journal.transaction(write=True) as db:
            s = self._state(db)
            view = self._view(s)
            publish = export or view["status"] != "RUNNING" or (initial and s["spec"]["policy"]["w7"])
            self._checkpoint("projecting")
            if initial or publish or s["human_direction"] or any(g["wiki"] for g in view["goals"].values()):
                self._project(s, view, publish=publish)
            elif not internal:
                # Preserve a previously requested iteration log across manual steps.
                path = self.journal.path.parent / f"{self.run_id}.iterations.jsonl"
                if path.exists():
                    self._iterations(s)
            return view if internal else _detach(view)

    def _iterations(self, s):
        iterations = "".join(encode({"ts": planner.iso(e["ts"]), "event_id": e["event_id"],
            "phase": "math-research", "direction": e["method"], "new_findings": int(e["novel"]),
            "stale_count": e["stale_count"], "pivot": e["pivot"]}) + "\n" for e in s["events"])
        atomic(self.journal.path.parent / f"{self.run_id}.iterations.jsonl", iterations)

    def _project(self, s, view, *, publish):
        spec = s["spec"]
        root = str(self.root)
        state = run_state.start_run(root, self.run_id, ["math-research", "proof-checker"],
                                    executor=spec["executor"],
                                    provisional_advances=spec["policy"]["provisional_advances"])
        out = self.folder / "handoff.json"
        phase = state["phases"][0]
        desired = "done" if s["waiting"] or view["current_reuse"] else "running"
        if s["cancelled"] and desired != "done":
            desired = "skipped"
        if phase["status"] in ("pending", "running", "done") and phase["status"] != desired:
            run_state.set_status(root, self.run_id, "math-research", desired, str(out) if publish else None)
        if s["cancelled"] and state["phases"][1]["status"] == "pending":
            run_state.set_status(root, self.run_id, "proof-checker", "skipped")
        # This reports only receipt eligibility, never a phase acceptance.
        gate = "math-reuse"
        eligibility = "PASS" if view["current_reuse"] else "BLOCKED"
        reasons = view["stop_reasons"] or ["independent review missing"]
        existing = state["gates"].get(gate, {})
        if (existing.get("verdict"), existing.get("reasons")) != (eligibility, reasons):
            run_state.record_gate_result(root, self.run_id, gate, eligibility, reasons)
        if not publish:
            return
        goal = s["rows"][s["head"]]
        audit_target = {"context": s["rows"][s["ctx"]], "goal": goal}
        if s["waiting"] or goal.get("wiki_goal"):
            from .proof import handoff
            audit_target = handoff(s["rows"][s["ctx"]], goal)
        events = [dict(_metadata(event), step=i) for i, event in enumerate(s["events"], 1)]
        atomic(out, encode(dict(view, audit_target=audit_target, events=events,
                                records=list(s["rows"].values()))) + "\n")
        if spec["policy"]["w7"]:
            link = self.root / "prompts" / self.run_id / "math-loop.json"
            if not link.exists():
                atomic(link, encode({"run_id": self.run_id, "handoff": str(out)}) + "\n")
        self._iterations(s)
        if s.get("automation"):
            from .proof import handoff
            for item in s["automation"]["completed"]:
                step = item["candidate_step"]
                binding = handoff(s["rows"][s["ctx"]], s["rows"][item["target"]])
                # Keep the original question available for formal review even
                # after the active goal has advanced to a follow-up.
                packet_path = self.folder / "candidates" / f"{step}.json"
                atomic(packet_path, encode(dict(run_id=self.run_id, audit_target=binding,
                       candidate=s["history"][step-1], candidate_step=step,
                       advisory_review=s["history"][item["review_step"]-1],
                       review_step=item["review_step"], proof_verdict=None, current_reuse=False)) + "\n")
            atomic(self.folder / "research.md", cycle.report(s, view))
        lines = [f"# {self.run_id}", "", f"**{view['status']}** · {s['head']}", goal["statement"],
                 "", f"Actions {view['steps']}/{spec['max_steps']} · Findings {view['findings']}",
                 f"Next {encode(view['next_action'] or view['stop_reasons'])}",
                 "Candidate results require separate verification.", ""]
        if len(s["events"]) > 5:
            lines.append("Latest five steps. Full evidence is in handoff.json and the journal.")
        for event in s["events"][-5:]:
            excerpt = event["detail"]
            if len(excerpt) > 320:
                excerpt = excerpt[:320] + "…"
            lines.append(f"- {event['target']} · {event['type']} · {excerpt}")
        atomic(self.folder / "status.md", "\n".join(lines) + "\n")

    def _control(self, op, event_id, **params):
        eid = _event_id(event_id)
        payload = dict(op=op, **params)
        with self.journal.transaction(write=True) as db:
            s = self._state(db)
            if not self._existing(db, eid, payload):
                if op == "automate":
                    require(not s.get("automation") and not s["pending"] and not s["cancelled"],
                            "cannot change policy or take over a pending action")
                    for name in ("max_repairs", "directions"):
                        require(type(params[name]) is int and 0 <= params[name] <= 1000, "invalid " + name)
                if op == "changed":
                    require(params["node"] in s["rows"] and s["rows"][params["node"]]["kind"] != "memory",
                            "unknown or foreign proof dependency")
                if op == "link":
                    row = s["rows"].get(params["node"])
                    require(row and row["kind"] == "goal" and not row.get("wiki_goal"), "invalid or existing link")
                    require(planner.routes.ID.fullmatch(params["wiki_goal"]), "versioned Wiki ID required")
                record = dict(payload, event_id=eid, request_digest=digest(payload))
                if op in ("reconcile", "reopen"):
                    planner.text(params["reason"], "human reason")
                    require(not s["cancelled"], "cancelled run is closed")
                if op == "reconcile":
                    task = s["pending"] or (s["tasks"][-1] if s["uncertain"] else None)
                    require(task and task["action_id"] == params["action_id"], "no such unresolved action")
                    if s["pending"]:
                        failure = dict(type="tool_failure", target=task["target"], detail=params["reason"])
                        record.update(reply=failure, output_digest=digest(failure), cost={"tokens": None,
                                      "elapsed_ms": None}, source="human-reconciliation", created=[])
                if op == "reopen":
                    require(not s["pending"] and not s["uncertain"] and
                            (s["waiting"] or s["stale"] >= 4 or s["failures"] >= s["spec"]["max_failures"]
                             or s.get("automation", {}).get("phase") == "blocked"
                             or "stale_candidate" in self._view(s)["stop_reasons"]),
                            "no paused obligation for human input")
                self.journal.append(db, record)
        return self._finish()

    def automate(self, max_repairs=3, directions=0, provider_digest=None, local_literature=False):
        """Record the policy once. Re-entering the loop cannot reset allowances."""
        require(type(local_literature) is bool, "invalid literature policy")
        return self._control("automate", "automatic-research-policy", max_repairs=max_repairs,
                             local_literature=local_literature,
                             directions=directions, **({"provider_digest": provider_digest} if provider_digest else {}))

    def reconcile(self, event_id, action_id, reason):
        """Operator confirms a dispatched task ended without a usable result."""
        return self._control("reconcile", event_id, action_id=action_id, reason=reason)

    def reopen(self, event_id, reason):
        """Request one more research action. This cannot sign a proof or add budget."""
        return self._control("reopen", event_id, reason=reason)

    def changed(self, event_id, node):
        return self._control("changed", event_id, node=node)

    def link(self, event_id, node, wiki_goal):
        return self._control("link", event_id, node=node, wiki_goal=wiki_goal)

    def cancel(self, event_id):
        return self._control("cancel", event_id)

    def _task(self, s, view, source):
        choice = view["next_action"]
        target = choice["target"]
        rows = s["rows"]
        goal = rows[target]
        ctx = rows[s["ctx"]]
        nearby = {target, s["head"]}
        for rid in choice["route_path"]:
            nearby.add(rows[rid]["head"])
        if choice["route"]:
            nearby.update(rows[choice["route"]]["needs"])
        versions = {"scheduler": 3, "executor": s["spec"]["executor"]}
        if source == "local-calculus":
            for rel in ("calculus.py", "_quadratic.py", "examples/oscillation_quadratic.py"):
                p = Path(__file__).parent / rel
                if p.is_file():
                    versions[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        task = dict(choice, goal={k:v for k,v in goal.items() if k != "statement"}, versions=versions,
                    head_digest=planner.signature(ctx, rows[s["head"]]),
                    human_direction=s["human_direction"],
                    context_digest=digest(ctx), goal_digest=planner.signature(ctx, goal),
                    budget=view["budget"],
                    source=source, attempt=len(s["tasks"]) + 1,
                    dependencies=[rows[k] for k in sorted(nearby - {target})],
                    source_state=view["source_state"],
                    references=[r for r in view["references"] if r["target"] in nearby or r["target"] == s["ctx"]],
                    wiki={k:view["goals"][k]["wiki"] for k in sorted(nearby) if view["goals"][k]["wiki"]},
                    invalidated=sorted(s["changes"]), omitted=view["omitted"],
                    expected={"type": sorted(planner.KINDS - {"review", "directions"}), "target": target,
                              "required": ["detail", "source_ref for observations"]})
        cycle.enrich(s, task, self.root)
        frame = packet.freeze(s, task, nearby)
        outgoing = packet.expand(s, frame)
        binding = dict(run_id=self.run_id, input_digest=digest(outgoing), action_id=uuid.uuid4().hex)
        frame.update(binding)
        outgoing.update(binding)
        return frame, outgoing

    def dispatch(self, source="codex-host", ticket=None):
        planner.text(source, "executor source")
        with self.journal.transaction(write=True) as db:
            s = self._state(db)
            if ticket is not None:
                eid = _event_id(ticket["event_id"])
                if self._existing(db, eid, {"op": "observe", "reply": ticket["reply"], "source": source}):
                    return {"duplicate": True}
            view = self._view(s)
            if view["status"] != "RUNNING":
                return None
            frame, task = self._task(s, view, source)
            self.journal.append(db, {"op": "dispatch", "event_id": "$"+task["action_id"], "task": frame})
            self._checkpoint("before_commit")
        self._checkpoint("dispatched")
        return _detach(task)

    def observe(self, event_id, reply, **binding):
        return self._observe(event_id, reply, internal=False, **binding)

    def _observe(self, event_id, reply, *, action_id, input_digest, context_digest, goal_digest,
                 source, internal=True, elapsed_ms=None, tokens=None):
        eid = _event_id(event_id)
        payload = {"op": "observe", "reply": reply, "source": source}
        require(tokens is None or type(tokens) is int and tokens >= 0, "invalid token count")
        require(elapsed_ms is None or type(elapsed_ms) is int and elapsed_ms >= 0, "invalid time cost")
        with self.journal.transaction(write=True) as db:
            s = self._state(db)
            binding = dict(action_id=action_id, input_digest=input_digest, context_digest=context_digest,
                           goal_digest=goal_digest, source=source)
            old = self._existing(db, eid, payload, action_id)
            if old:
                require(all(old.get(k) == v for k, v in binding.items()) and
                        old.get("cost", {}).get("tokens") == tokens, "event ID conflict: " + eid)
                return _detach(self._view(s))
            task = s["pending"]
            why = None
            if not task or any(task[k] != v for k, v in binding.items()):
                why = "unknown, stale or mismatched action"
            elif s["cancelled"] or task["invalidated"] != sorted(s["changes"]):
                why = "cancelled or invalidated during execution"
            elif planner.budget(s)["seconds_left"] == 0:
                why = "result arrived after deadline"
            elif task.get("source_state") != planner.live_sources(self.root, s)[2]:
                why = "source or audit changed during execution"
            elif isinstance(reply, dict) and reply.get("target", task["target"]) != task["target"]:
                why = "response for a different goal"
            elif tokens is not None and s["spec"]["tokens"] is not None and tokens > planner.budget(s)["tokens_left"]:
                why = "result exceeded remaining tokens"
            entry = dict(event_id=eid, request_digest=digest(payload), output_digest=digest(reply),
                         reply=reply, **binding)
            if why:
                entry.update(op="quarantine", reason=why, cost=dict(tokens=tokens, elapsed_ms=elapsed_ms))
            else:
                created = planner.prepare_reply(s, task, reply)
                entry.update(op="observe", created=created, cost=dict(elapsed_ms=elapsed_ms, tokens=tokens))
            self.journal.append(db, entry)
            self._state(db)  # validate transition before commit, discard cache on rollback
            self._checkpoint("before_commit")
        self._checkpoint("observed")
        return self._finish(internal=internal)

    @staticmethod
    def binding(task):
        return {key: task[key] for key in ("action_id", "input_digest", "context_digest",
                                           "goal_digest", "source")}

    def run(self, backend, *, source=None, timeout=None, limit=None):
        with self.journal.batch():
            return _detach(self._drive(backend, source, timeout, limit))

    def _drive(self, backend, source, timeout, limit):
        source = source or getattr(backend, "source", "local")
        require(timeout is None or (isinstance(timeout, (int, float)) and math.isfinite(timeout)
                                    and timeout > 0), "invalid timeout")
        attempts = 0
        result = None
        while limit is None or attempts < limit:
            ticket = backend.ticket() if isinstance(backend, Replay) else None
            if isinstance(backend, Replay) and ticket is None:
                break
            task = self.dispatch(source, ticket)
            if task is None:
                break
            if task.get("duplicate"):
                backend.replies.popleft()
                continue
            eid = ticket["event_id"] if ticket else "answer-" + task["action_id"]
            attempts += 1
            started = time.perf_counter()
            limits = [t for t in (timeout, task["budget"]["seconds_left"]) if t is not None]
            tokens = None
            acknowledgement = self.binding(task)
            try:
                reply = _timed_call(backend, task, min(limits) if limits else None)
                if isinstance(reply, HostResult):
                    envelope = reply.body
                    reply = envelope["reply"]
                    tokens = envelope.get("tokens")
                    eid = _event_id(envelope.get("event_id", eid))
                    acknowledgement = {key: envelope.get(key) for key in acknowledgement}
                if isinstance(reply, dict) and "tokens" in reply:
                    reply = dict(reply)
                    tokens = reply.pop("tokens")
                    if type(tokens) is not int or tokens < 0:
                        tokens = None
                        raise ValueError("invalid usage")
                if not isinstance(reply, dict) or not reply:
                    raise ValueError("empty or malformed response")
                encode(reply)
            except Exception as error:
                reply = {"type": "tool_failure", "target": task["target"],
                         "detail": type(error).__name__, "uncertain": isinstance(error, TimeoutError)}
            elapsed = int((time.perf_counter() - started) * 1000)
            try:
                result = self._observe(eid, reply, **acknowledgement, elapsed_ms=elapsed, tokens=tokens)
            except (TypeError, ValueError) as err:
                if ticket is not None or "event ID conflict" in str(err):
                    raise
                result = self._observe(eid, {"type": "tool_failure", "target": task["target"],
                                      "detail": "malformed response: " + type(err).__name__},
                                      **self.binding(task), elapsed_ms=elapsed, tokens=tokens)
            if result["status"] != "RUNNING" or result["pending"]:
                return result
        return result if result is not None else self.status()
