"""Project-local ARIS Math driver. All executors return candidates, never approvals."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sqlite3
import sys

from .journal import decode, encode, require
from .session import HostResult, Session


def output(value):
    sys.stdout.buffer.write((encode(value) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()


def read(path):
    return decode(sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes())


def stdio(task):
    """A host may drive an entire bounded run through one NDJSON connection."""
    output({"op": "dispatch", "task": task})
    # Read a single frame. A timed-out daemon reader must not hold a lock
    # on Python's buffered stdin while the interpreter is shutting down.
    response = bytearray()
    while len(response) <= 2_000_000:
        chunk = os.read(sys.stdin.fileno(), 16384)
        if not chunk:
            raise TimeoutError("host disconnected after dispatch")
        part, end, extra = chunk.partition(b"\n")
        response.extend(part)
        if end:
            require(not extra.strip() and len(response) <= 2_000_000, "expected one bounded reply")
            return HostResult(decode(response))
    raise TimeoutError("host exceeded the response limit")


def brief(view):
    """Keep host responses small. Unabridged state and receipts remain queryable."""
    if not isinstance(view, dict) or "dispatch_targets" not in view:
        return view
    result = {key: view[key] for key in (
        "run_id", "status", "active_goal", "current_reuse", "proof_verdict", "stop_reasons",
        "steps", "findings", "pivot", "stale_count", "budget", "pending", "next_action",
        "affected_routes", "downstream_recheck", "invalidated_goals", "handoff")}
    if "automation" in view:
        result["automation"] = view["automation"]
    result["memory_count"] = len(view["memory_used"])
    result["quarantined"] = len(view["quarantine"])
    if view["events"]:
        event = view["events"][-1]
        result["last"] = {k: event[k] for k in ("event_id", "type", "target", "classification")}
        result["last"].update(excerpt=event["detail"][:320], step=view["steps"],
                              truncated=len(event["detail"]) > 320)
    return result


def parser():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--root", type=Path, default=Path.cwd())
    p.add_argument("--run", required=True, dest="run_id", help="project-local run ID")
    p.add_argument("--brief", action="store_true", help="return only current decisions and the latest excerpt")
    subs = p.add_subparsers(dest="op", required=True)
    start = subs.add_parser("start", help="freeze a question or a complete versioned graph")
    auto = subs.add_parser("auto", allow_abbrev=False, help="start or continue research with a fresh critic and repair loop")
    auto.add_argument("--local-literature", action="store_true",
                      help="include up to three screened excerpts from the project math library")
    auto.add_argument("--worker-command", help="trusted JSON argv for a stdin/stdout research worker (default Codex)")
    auto.add_argument("--review-command", help="separate trusted JSON argv for advisory reviews")
    auto.add_argument("--model", help="Codex researcher model")
    auto.add_argument("--review-model", help="Codex critic model")
    auto.add_argument("--draft-file", type=Path, help="review and repair a supplied proof first")
    auto.add_argument("--max-repairs", type=int, help="repairs per candidate (default 3)")
    auto.add_argument("--directions", type=int, help="additional ranked questions (default 0)")
    auto.add_argument("--batch", type=int, help="pause after this many actions")
    auto.add_argument("--timeout", type=float, default=300, help="seconds per inference")
    auto.add_argument("--interval", type=float, default=0, help="seconds between actions")
    auto.add_argument("--detach", action="store_true", help="continue in a background process")
    for cmd in (start, auto):
        src = cmd.add_mutually_exclusive_group(required=cmd is start)
        src.add_argument("--question")
        src.add_argument("--question-file", type=Path)
        src.add_argument("--spec", help="JSON file with context, goal, snapshot, or -")
        cmd.add_argument("--max-steps", type=int)
        cmd.add_argument("--seconds", type=int)
        cmd.add_argument("--tokens", type=int)
        cmd.add_argument("--max-failures", type=int)
        cmd.add_argument("--context-id", help="explicit versioned context ID for general math runs (e.g. Opt@1)")
        cmd.add_argument("--context-name", help="human-readable domain/context name for general math runs")
        cmd.add_argument("--assumption", action="append", default=[], help="explicit hypothesis (repeatable)")
        cmd.add_argument("--no-memory", action="store_true")
        cmd.add_argument("--w7", action="store_true", help="explicitly link a new W7 run directory")
        cmd.add_argument("--strict", action="store_true", help="provisional reviews cannot advance workflow phases")
        cmd.add_argument("--executor", default="codex")
    subs.add_parser("event", help="fetch one full observation").add_argument("step", type=int)
    subs.add_parser("snapshot").add_argument("--jsonl", action="store_true", help="stream records for routes.py")
    for op in ("status", "next", "dispatch", "export", "probes"):
        subs.add_parser(op)
    for cmd in (start, subs.add_parser("run"), subs.add_parser("resume")):
        cmd.add_argument("--backend", choices=("local", "example-oscillation", "stdio"), required=cmd.prog.endswith(" run"),
                         help="NDJSON host exchanges (stdio) or legacy scalar oscillation example (local / example-oscillation)")
        cmd.add_argument("--timeout", type=float, help="maximum seconds per backend attempt")
    probe = subs.add_parser("probe", help="run a built-in (sympy/numeric/lean4) or custom local checker and validate its result")
    probe.add_argument("script", help="built-in probe name (sympy, numeric, lean4) or path to a local Python checker")
    probe.add_argument("action")
    probe.add_argument("data", type=Path)
    probe.add_argument("--timeout", type=float, default=60.0, help="maximum seconds for probe execution (default: 60)")
    subs.add_parser("observe").add_argument("--result", default="-", help="bound observation JSON file or stdin")
    for op in ("changed", "cancel", "link", "reconcile", "reopen"):
        cmd = subs.add_parser(op)
        cmd.add_argument("--event", required=True)
        if op in ("changed", "link"):
            cmd.add_argument("--node", required=True)
        if op in ("reconcile", "reopen"):
            cmd.add_argument("--reason", required=True)
        if op == "link":
            cmd.add_argument("--wiki-goal", required=True)
        if op == "reconcile":
            cmd.add_argument("--action-id", required=True)
    return p


def execute(args):
    session = Session(args.root, args.run_id)
    automatic = args.op == "auto"
    if automatic:
        from .runner import run_auto
        if args.question is None and args.question_file is None and args.spec is None:
            require(not any(getattr(args, key) is not None for key in
                    ("max_steps", "max_failures", "seconds", "tokens", "context_id", "context_name"))
                    and not args.assumption, "budgets and assumptions are fixed at start")
            return run_auto(session, args)
    if args.op == "start" or automatic:
        if args.spec:
            spec = read(args.spec)
            require(isinstance(spec, dict) and set(spec) <= {
                "context", "goal", "snapshot", "methods", "max_steps", "max_failures", "seconds", "tokens"},
                "unsupported run input")
        else:
            question = args.question if args.question is not None else args.question_file.read_text(encoding="utf-8-sig")
            if automatic or args.context_id or args.context_name or args.assumption:
                ctx_id = args.context_id or "Math@1"
                ctx_name = args.context_name or "general mathematical research"
                assumptions = list(args.assumption) or ["Use only the hypotheses in the original question."]
                spec = {
                    "context": ctx_id,
                    "goal": "T@1",
                    "snapshot": [
                        {"id": ctx_id, "ctx": ctx_id, "kind": "context", "name": ctx_name,
                         "logic": "classical", "assumptions": assumptions},
                        {"id": "T@1", "ctx": ctx_id, "kind": "goal", "name": "research question",
                         "statement": question},
                    ],
                }
            else:
                from .calculus import specification
                spec = specification(question)
            spec["source"] = question
        if automatic:
            spec.setdefault("max_steps", 24)
        if not args.strict and not automatic:
            from tools.review_gate import derive_model_family
            provisional = derive_model_family(args.executor) == "openai"
        else:
            provisional = False
        for key in ("max_steps", "max_failures", "seconds", "tokens"):
            if getattr(args, key) is not None:
                spec[key] = getattr(args, key)
        result = session.start(**spec, memory=not args.no_memory, executor=args.executor,
                               w7=args.w7, provisional_advances=provisional)
        if automatic:
            return run_auto(session, args)
    elif args.op == "event":
        return session.event(args.step)
    elif args.op == "export":
        return session.export()
    elif args.op == "resume":
        result = session.resume()
    elif args.op == "status":
        return session.status()
    elif args.op == "next":
        state = session.status()
        return {k: state[k] for k in ("status", "stop_reasons", "pending", "next_action", "budget")}
    elif args.op == "snapshot":
        return session.snapshot()
    elif args.op == "dispatch":
        return session.dispatch() or session.status()
    elif args.op == "probes":
        from .probes import list_probes
        return {"protocol_version": 1, "probes": list_probes()}
    elif args.op == "probe":
        from .observations import Probe
        return session.run(Probe(args.script, args.action, args.data, timeout=args.timeout), limit=1)
    elif args.op == "observe":
        return session.observe(**read(args.result))
    elif args.op == "changed":
        return session.changed(args.event, args.node)
    elif args.op == "link":
        return session.link(args.event, args.node, args.wiki_goal)
    elif args.op == "cancel":
        return session.cancel(args.event)
    elif args.op == "reconcile":
        return session.reconcile(args.event, args.action_id, args.reason)
    elif args.op == "reopen":
        return session.reopen(args.event, args.reason)
    if args.backend in ("local", "example-oscillation"):
        from .calculus import solve
        return session.run(solve, source="local-calculus", timeout=args.timeout)
    if args.backend == "stdio":
        return session.run(stdio, source="codex-stdio", timeout=args.timeout)
    return result


def main():
    args = parser().parse_args()
    try:
        result = execute(args)
        if args.op == "snapshot" and args.jsonl:
            for row in result:
                output(row)
        else:
            output(brief(result) if args.brief else result)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, RuntimeError) as exc:
        print(encode({"error": str(exc), "proof_verdict": None}), file=sys.stderr)
        return 2
    return 0
