"""Small dispatch packets. Store references into the validated run, not old replies."""
from __future__ import annotations

from .journal import digest, encode, require

MAX_REPLY_BYTES = 8192
MEMORY_EXCERPTS = 4


def select(state, target, nearby, source):
    """Pin the revision and required calculations, plus the latest relevant feedback."""
    goal = state["rows"][target]
    selected = []
    latest = False
    revision = False
    for i in range(len(state["history"])-1, -1, -1):
        event = state["events"][i]
        if not revision and event.get("revision") == target:
            selected.append(i)
            revision = True
        elif source == "local-calculus" and event["target"] == target and event["type"] == "observation":
            # Keep even mismatched observations. The executor must detect drift.
            selected.append(i)
        elif not latest and event["target"] in nearby:
            selected.append(i)
            latest = True
        if latest and (revision or not goal.get("derived_from")) and source != "local-calculus":
            break
    return sorted(selected)


def history_item(state, index, source):
    row = state["history"][index]
    event = state["events"][index]
    if source == "local-calculus" and (event.get("revision") or row["type"] == "observation"):
        # The local solver recomputes the expression and compares this digest.
        return dict(target=event["target"], type=row["type"], recorded_digest=event["output_digest"],
                    kind=row.get("artifact", {}).get("kind"), revision=event.get("revision"))
    if len(encode(row).encode()) > MAX_REPLY_BYTES:
        return dict(type=row["type"], target=event["target"], truncated=True,
                    step=index+1, output_digest=event["output_digest"])
    return row


def freeze(state, task, nearby):
    """Freeze the exact indices at dispatch. Live audits are never read during reconstruction."""
    source = task["source"]
    critic = task["method"] == "review"
    selected = [] if critic else select(state, task["target"], nearby, source)
    events = {state["events"][i]["event_id"] for i in selected}
    # Don't smuggle the full event stream back through candidate rows.
    # Keep both signs for each premise. Reviewed records are never thinned.
    evidence, seen = [], set()
    skipped = 0
    for key, row in reversed(state["rows"].items()):
        if row.get("target") not in nearby or row.get("event_id") in events:
            continue
        if row["kind"] == "evidence" and row["stage"] == "candidate":
            if critic and row["target"] == task["target"] and row["sign"] == "+":
                skipped += 1
                continue
            role = (row["target"], row["sign"])
            if role in seen or len(encode(row).encode()) > MAX_REPLY_BYTES:
                skipped += 1
                continue
            seen.add(role)
        evidence.append(key)
    evidence.reverse()
    if skipped:
        task["evidence_omitted"] = skipped
    prior = state["spec"]["prior"]
    # Previously blocked routes matter more than another copy of a positive observation.
    memory = sorted(range(len(prior)), key=lambda i: prior[i]["type"] not in
                    ("route_blocked", "gap", "counterexample_candidate"))[:MEMORY_EXCERPTS]
    task["packet"] = dict(history=selected, evidence=evidence, memory=[] if critic else memory)
    return task


def expand(state, frame):
    if not frame or "packet" not in frame:
        return frame  # pre-refactor pending task, including the original input digest
    task = dict(frame)
    indices = task.pop("packet")
    rows = state["rows"]
    selected = indices["history"]
    task.update(context=rows[state["ctx"]], statement=rows[task["target"]]["statement"],
                history=[history_item(state, i, task["source"]) for i in selected],
                evidence=[rows[k] for k in indices["evidence"]],
                memory=[state["spec"]["prior"][i] for i in indices["memory"]])
    if len(selected) < task["attempt"] - 1:
        task["history_omitted"] = task["attempt"] - 1 - len(selected)
        task["history_steps"] = [i+1 for i in selected]
    if len(indices["memory"]) < len(state["spec"]["prior"]):
        task["memory_omitted"] = len(state["spec"]["prior"]) - len(indices["memory"])
    if "input_digest" in task:
        expected = digest({k: v for k, v in task.items() if k not in ("input_digest", "action_id", "run_id")})
        require(expected == task["input_digest"], "pending packet mismatch; reconcile before continuing")
    return task
