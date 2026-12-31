"""Bounded foreground and detached math workers using the same SQLite action journal."""

from __future__ import annotations

import math
import os
from pathlib import Path
import subprocess
import sys
import time
from contextlib import contextmanager

from .journal import atomic, decode, digest, encode, require
from .worker import Worker


@contextmanager
def _owner(folder):
    """Process-scoped lock. A crashed scheduler cannot leave a stale lock."""
    folder.mkdir(exist_ok=True, parents=True)
    with (folder / "worker.lock").open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("another automatic worker owns this run") from exc
        yield


def _commit(session, task, receipt):
    require(receipt["binding"] == session.binding(task), "receipt belongs to a different action")
    eid = "auto-" + task["action_id"]
    try:
        return session.observe(
            eid,
            receipt["reply"],
            **receipt["binding"],
            elapsed_ms=receipt["elapsed_ms"],
            tokens=receipt["tokens"],
        )
    except (KeyError, TypeError, ValueError) as exc:
        # Only a rejected response can be replaced by a failure. A journal error
        # or a failure after commit must propagate, never overwrite an event.
        if session.status()["pending"] != task:
            raise
        failure = dict(
            type="tool_failure", target=task["target"], detail="invalid response: " + str(exc)[:320]
        )
        return session.observe(
            eid, failure, **session.binding(task), elapsed_ms=receipt["elapsed_ms"], tokens=receipt["tokens"]
        )


def _request(session, worker, task, draft, timeout):
    started = time.monotonic()
    tokens = None
    remaining = task["budget"]["seconds_left"]
    try:
        if draft:
            reply = dict(
                type="proof_candidate", target=task["target"], detail=draft, source_ref="provided-draft"
            )
            tokens = 0
        else:
            reply, tokens = worker.invoke(task, min(timeout, remaining) if remaining is not None else timeout)
    except (subprocess.TimeoutExpired, TimeoutError):
        reply = dict(type="tool_failure", target=task["target"], detail="worker timeout", uncertain=True)
    except (RuntimeError, OSError, KeyError, ValueError, TypeError) as exc:
        reply = dict(
            type="tool_failure", target=task["target"], detail=f"{type(exc).__name__}: {str(exc)[:300]}"
        )
    return dict(
        binding=session.binding(task),
        reply=reply,
        tokens=tokens,
        elapsed_ms=int(1000 * (time.monotonic() - started)),
    )


def _drive(session, worker, args, draft):
    folder = session.folder
    receipt_path = folder / "ready.json"

    def publish(state, steps):
        atomic(
            folder / "worker.json",
            encode(
                dict(state=state, pid=os.getpid(), updated=time.time(), steps=steps, run_id=session.run_id)
            )
            + "\n",
        )

    view = session.status()
    if view["pending"] and receipt_path.exists() and "cancelled" not in view["stop_reasons"]:
        receipt = decode(receipt_path.read_bytes())
        if receipt["binding"] == session.binding(view["pending"]):
            view = _commit(session, view["pending"], receipt)
            receipt_path.unlink(missing_ok=True)
    require(
        not draft or (not view["steps"] and not view["pending"] and view["status"] == "RUNNING"),
        "a draft can only be imported at the first step",
    )
    count = 0
    while view["status"] == "RUNNING" and (args.batch is None or count < args.batch):
        if count and args.interval:
            wake = time.monotonic() + args.interval
            publish("SLEEPING", view["steps"])
            while time.monotonic() < wake:
                time.sleep(max(0, min(1, wake - time.monotonic())))
                if session.status()["status"] != "RUNNING":
                    break
        task = session.dispatch("provided-draft" if draft else "auto-worker")
        if not task:
            break
        publish(task["method"], task["attempt"] - 1)
        receipt = _request(session, worker, task, draft, args.timeout)
        # Commit the response locally before appending to the journal. Never
        # re-spend an unresolved inference on a blind resume.
        atomic(receipt_path, encode(receipt) + "\n")
        view = _commit(session, task, receipt)
        receipt_path.unlink(missing_ok=True)
        draft = None
        count += 1
    view = session.export()
    publish("PAUSED" if view["status"] == "RUNNING" else view["status"], view["steps"])
    return view


def run_auto(session, args):
    require(
        math.isfinite(args.timeout)
        and args.timeout > 0
        and math.isfinite(args.interval)
        and args.interval >= 0,
        "invalid timeout or interval",
    )
    require(args.batch is None or args.batch > 0, "batch must be positive")
    worker = Worker(args.worker_command, args.review_command, args.model, args.review_model)
    draft = None
    if args.draft_file:
        draft = args.draft_file.read_text(encoding="utf-8-sig")
        require(
            draft.strip() and len(draft) <= 100000, "expected a nonempty draft of at most 100000 characters"
        )
    view = session.status()
    current = view.get("automation", {})
    repairs = current.get("max_repairs", 3) if args.max_repairs is None else args.max_repairs
    directions = current.get("directions", 0) if args.directions is None else args.directions
    if draft:
        require(
            not view["steps"]
            and view["next_action"]
            and view["next_action"]["target"] == view["active_goal"],
            "a supplied draft must address the first dispatched main goal",
        )
    if view["pending"] and not current:
        return view
    provider = digest([worker.writer, worker.reader, worker.model, worker.review_model])
    if current:
        require(
            not args.local_literature or current["local_literature"],
            "local literature must be selected at the first automatic dispatch",
        )
        require(
            current.get("provider_digest") in (None, provider),
            "resume with the original worker and reviewer options",
        )
        require(
            (repairs, directions) == (current["max_repairs"], current["directions"]),
            "repair and direction budgets are fixed at start",
        )
    else:
        if args.local_literature:
            require(
                (session.root / ".aris/knowledge/math_kb.sqlite").is_file(),
                "no project math library, omit --local-literature or ingest sources first",
            )
        view = session.automate(repairs, directions, provider, args.local_literature)
    if args.detach:
        require(view["status"] == "RUNNING", "run is not ready for dispatch")
        require(not draft or not view["steps"], "draft already supplied")
        driver = Path(__file__).resolve().parents[1] / "aris_math.py"
        # The initial problem is already frozen. Never reread --spec - or a mutable question file.
        argv = [
            sys.executable,
            "-B",
            str(driver),
            "--root",
            str(session.root),
            "--run",
            session.run_id,
            "--brief",
            "auto",
        ]
        for key in (
            "batch",
            "interval",
            "timeout",
            "worker_command",
            "review_command",
            "model",
            "review_model",
            "draft_file",
        ):
            value = getattr(args, key)
            if value is not None:
                argv.extend(["--" + key.replace("_", "-"), str(value)])
        options = (
            {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
            if os.name == "nt"
            else {"start_new_session": True}
        )
        session.folder.mkdir(parents=True, exist_ok=True)
        with (session.folder / "worker.log").open("ab") as log:
            child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, **options)
        return dict(
            pid=child.pid,
            run_id=session.run_id,
            worker=str(session.folder / "worker.json"),
            log=str(session.folder / "worker.log"),
        )
    with _owner(session.folder), session.journal.batch():
        try:
            return _drive(session, worker, args, draft)
        except (Exception, KeyboardInterrupt):
            atomic(
                session.folder / "worker.json",
                encode(dict(state="INTERRUPTED", pid=os.getpid(), updated=time.time(), run_id=session.run_id))
                + "\n",
            )
            raise
