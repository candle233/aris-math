#!/usr/bin/env python3
"""Project-local hook telemetry with a separate, coarse global allowlist."""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

# Unrecognized tool names (including custom MCP server names) stay local.
GLOBAL_TOOLS = {"Bash", "Skill", "Read", "Write", "Edit", "Glob", "Grep"}


def label(value: object) -> str:
    """Keep bounded identifiers only. Never summarize free text."""
    if isinstance(value, str) and re.fullmatch(r"[\w][\w.:-]{0,127}", value):
        return value
    return ""


def records(payload: dict, ts: str) -> tuple[dict, dict] | None:
    hook = payload.get("hook_event_name")
    local = {"ts": ts, "session": label(payload.get("session_id"))}
    shared = {"day": ts[:10]}
    if hook in ("PostToolUse", "PostToolUseFailure"):
        tool = label(payload.get("tool_name")) or "unknown"
        kind = "tool_call"
        if tool == "Skill":
            kind = "skill_invoke"
            params = payload.get("tool_input")
            if isinstance(params, dict):
                local["skill"] = label(params.get("skill"))
        elif tool.startswith("mcp__codex__"):
            kind = "codex_call"

        # Retain the old event keys for consumers, including tool_failure
        # for *all* failures. The kind and outcome are independent dimensions.
        failed = hook == "PostToolUseFailure"
        event = "tool_failure" if failed else (hook if kind == "tool_call" else kind)
        fields = {"tool_kind": kind, "tool_status": "failure" if failed else "success"}
        local.update(fields, tool=tool)
        shared.update(fields, tool=tool if tool in GLOBAL_TOOLS else "other")
    elif hook == "UserPromptSubmit":
        prompt = payload.get("prompt")
        event = "user_prompt"
        if isinstance(prompt, str) and prompt.startswith("/"):
            command = label(prompt.split(None, 1)[0][1:])
            if command:
                event = "slash_command"
                local["command"] = "/" + command
    elif hook == "SessionStart":
        event = "session_start"
        local["model"] = label(payload.get("model"))
    elif hook == "SessionEnd":
        event = "session_end"
    else:
        return None

    local["event"] = shared["event"] = event
    return local, shared


def append(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def main(project: Path, home: Path) -> None:
    try:
        payload = json.load(sys.stdin.buffer)
    except (ValueError, RecursionError):
        return
    if not isinstance(payload, dict):
        return
    rows = records(payload, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    if not rows:
        return

    relative = Path(".aris/meta/events.jsonl")
    local, shared = project / relative, home / relative
    # When the home directory itself is the project, use the stricter schema once.
    if local.resolve() != shared.resolve() and not (
        local.exists() and shared.exists() and local.samefile(shared)
    ):
        append(local, rows[0])
    append(shared, rows[1])


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
