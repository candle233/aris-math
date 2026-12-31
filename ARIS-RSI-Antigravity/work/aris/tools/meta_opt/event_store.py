#!/usr/bin/env python3
"""ARIS Workflow M: Event logging, readiness accounting, and local replay.

Fixes data-quality defects in the passive meta-optimize pipeline:
- Preserves tool/skill identity AND failure status on PostToolUseFailure
  (Skill / MCP / Bash / file tools never lose failure markers).
- Separates tool_type, call outcome, research_verdict, workflow_status,
  provenance source/version, and failure_reason.
- Keeps legacy v1 logs backwards-compatible: historical skill_invoke/codex_call
  records without an outcome field stay 'unknown' (never backfilled as success).
- Minimizes project-local logs by default (opt-in verbose for debugging) and
  disables global raw event logging by default (optional anonymized summary only).
- Deduplicates duplicate deliveries via stable event identity (never by raw
  timestamp or identical args) and handles same-second events, concurrency,
  corrupted/truncated lines, empty files, legacy cursors, and log rotation.

Stdlib only (Python 3.10+). Cross-platform (Linux, macOS, Windows Git Bash).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

SCHEMA_VERSION = 2
TOOL_VERSION = "meta-opt/2.0"
DEFAULT_MAX_BYTES = 5 * 1024 * 1024  # 5 MiB project log rotation ceiling
USAGE_REMINDER_THRESHOLD = 5

_FAILURE_TOKENS = {
    "failed", "failure", "error", "tool_failure", "posttoolusefailure",
    "skill_failure", "codex_failure", "mcp_failure",
}
_SUCCESS_TOKENS = {"success", "succeeded", "ok", "passed"}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_ts(ts: Any) -> Optional[datetime]:
    """Parse an ISO-8601 UTC timestamp string safely (seconds or microseconds)."""
    if not isinstance(ts, str) or not ts.strip():
        return None
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _sanitize_code(text: Any, max_len: int = 64) -> Optional[str]:
    if not isinstance(text, str) or not text.strip():
        return None
    cleaned = re.sub(r"[^A-Za-z0-9_.:/-]+", "_", text.strip())
    return cleaned[:max_len] or None


def _classify_tool_type(tool_name: str) -> str:
    if not tool_name:
        return "other"
    if tool_name == "Skill":
        return "skill"
    if tool_name.startswith("mcp__") or tool_name in ("spawn_agent",):
        return "mcp"
    if tool_name == "Bash":
        return "bash"
    if tool_name in ("Read", "Write", "Edit", "MultiEdit", "Glob", "Grep", "NotebookEdit"):
        return "file"
    return "other"


def _extract_failure_reason(payload: Dict[str, Any], verbose: bool) -> Tuple[Optional[str], Optional[str]]:
    """Return (failure_reason_code, optional_detail)."""
    raw_code = payload.get("error_code") or payload.get("failure_code") or payload.get("reason_code")
    raw_msg = (
        payload.get("error")
        or payload.get("failure_reason")
        or payload.get("tool_error")
        or payload.get("error_message")
        or ""
    )
    if isinstance(raw_msg, dict):
        raw_code = raw_code or raw_msg.get("code") or raw_msg.get("type")
        raw_msg = raw_msg.get("message") or raw_msg.get("detail") or ""
    msg_str = str(raw_msg).strip() if raw_msg else ""

    code = _sanitize_code(raw_code) if raw_code else None
    if not code:
        lower = msg_str.lower()
        if "timeout" in lower or "timed out" in lower:
            code = "timeout"
        elif "permission" in lower or "denied" in lower:
            code = "permission_denied"
        elif "not found" in lower or "no such file" in lower:
            code = "not_found"
        elif "oom" in lower or "out of memory" in lower:
            code = "oom"
        elif msg_str:
            code = "tool_error"
        else:
            code = "unspecified_failure"

    detail = msg_str[:240] if (verbose and msg_str) else None
    return code, detail


def _stable_dedup_key(payload: Dict[str, Any], hook_event: str, session_id: str) -> Optional[str]:
    """Compute a stable event identity ONLY from explicit delivery/tool IDs.

    Never deduplicate by timestamp or identical arguments, so two genuinely
    separate calls with the same skill and args in the same second stay distinct.
    """
    explicit = payload.get("event_id") or payload.get("delivery_id") or payload.get("idempotency_key")
    if isinstance(explicit, str) and explicit.strip():
        return f"explicit:{explicit.strip()}"
    tool_use_id = payload.get("tool_use_id")
    if isinstance(tool_use_id, str) and tool_use_id.strip():
        return f"tool:{hook_event}:{session_id}:{tool_use_id.strip()}"
    return None


def build_record(
    payload: Dict[str, Any],
    *,
    source_origin: str = "claude_hook",
    verbose: bool = False,
    ts: Optional[str] = None,
) -> Dict[str, Any]:
    """Convert a raw hook/wrapper JSON payload into a minimized v2 event record."""
    hook_event = str(payload.get("hook_event_name") or payload.get("event") or "unknown")
    session_id = str(payload.get("session_id") or payload.get("session") or "")
    dedup_key = _stable_dedup_key(payload, hook_event, session_id)
    event_id = (
        f"evt-{_sha256_text(dedup_key)[:20]}"
        if dedup_key
        else f"evt-{uuid.uuid4().hex[:20]}"
    )

    record: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "event_id": event_id,
        "dedup_key": dedup_key,
        "ts": ts or (payload.get("ts") if isinstance(payload.get("ts"), str) and parse_ts(payload.get("ts")) else _utc_now()),
        "session": session_id,
        "hook_event": hook_event,
        "event": hook_event,
        "tool_type": None,
        "outcome": "unknown",
        "research_verdict": str(payload.get("research_verdict") or "unknown"),
        "workflow_status": str(payload.get("workflow_status") or "unknown"),
        "source_origin": str(payload.get("source_origin") or source_origin),
        "source_version": str(payload.get("source_version") or TOOL_VERSION),
    }

    if hook_event in ("PostToolUse", "PostToolUseFailure"):
        tool_name = str(payload.get("tool_name") or "")
        tool_input = payload.get("tool_input")
        if not isinstance(tool_input, dict):
            tool_input = {}
        is_failure = hook_event == "PostToolUseFailure"
        tool_type = _classify_tool_type(tool_name)

        record["tool"] = tool_name
        record["tool_type"] = tool_type
        record["outcome"] = "failure" if is_failure else "success"
        if payload.get("tool_use_id"):
            record["tool_use_id"] = str(payload["tool_use_id"])

        if is_failure:
            code, detail = _extract_failure_reason(payload, verbose=verbose)
            record["failure_reason"] = code
            if detail:
                record["failure_detail"] = detail

        if tool_name == "Skill":
            # Preserve backwards-compatible event="skill_invoke" while keeping
            # outcome="failure" / hook_event="PostToolUseFailure" intact!
            record["event"] = "skill_invoke"
            record["skill"] = str(tool_input.get("skill") or "")
            raw_args = str(tool_input.get("args") or "")
            record["has_args"] = bool(raw_args.strip())
            record["args_len"] = len(raw_args)
            if verbose and raw_args:
                record["args"] = raw_args[:200]
        elif tool_name.startswith("mcp__codex__"):
            record["event"] = "codex_call"
            raw_prompt = str(tool_input.get("prompt") or "")
            record["input_len"] = len(raw_prompt)
            if verbose and raw_prompt:
                record["input_summary"] = raw_prompt[:150]
        elif tool_name.startswith("mcp__"):
            record["event"] = "mcp_call"
            record["input_len"] = len(json.dumps(tool_input, ensure_ascii=False))
        elif tool_name == "Bash":
            record["event"] = "tool_failure" if is_failure else "PostToolUse"
            raw_cmd = str(tool_input.get("command") or "")
            record["input_len"] = len(raw_cmd)
            if verbose and raw_cmd:
                record["input_summary"] = raw_cmd[:200]
        elif tool_name in ("Edit", "Write", "Read"):
            record["event"] = "tool_failure" if is_failure else "PostToolUse"
            raw_path = str(tool_input.get("file_path") or "")
            record["input_len"] = len(raw_path)
            if verbose and raw_path:
                record["input_summary"] = raw_path[:200]
        else:
            record["event"] = "tool_failure" if is_failure else "PostToolUse"

    elif hook_event == "UserPromptSubmit":
        prompt = str(payload.get("prompt") or "")
        record["outcome"] = "observed"
        if prompt.startswith("/"):
            parts = prompt.split(None, 1)
            record["event"] = "slash_command"
            record["command"] = parts[0][:64]
            rest = parts[1] if len(parts) > 1 else ""
            record["has_args"] = bool(rest.strip())
            record["args_len"] = len(rest)
            if verbose and rest:
                record["args"] = rest[:120]
        else:
            record["event"] = "user_prompt"
            record["prompt_len"] = len(prompt)
            if verbose and prompt:
                record["prompt_preview"] = prompt[:100]

    elif hook_event == "SessionStart":
        record["event"] = "session_start"
        record["outcome"] = "observed"
        record["source"] = str(payload.get("source") or "")
        record["model"] = str(payload.get("model") or "")

    elif hook_event == "SessionEnd":
        record["event"] = "session_end"
        record["outcome"] = "observed"

    elif hook_event in ("WorkflowComplete", "workflow_complete"):
        # Independent workflow completion evidence — separated from tool invocations.
        record["event"] = "workflow_complete"
        ev_ref = payload.get("completion_evidence")
        has_evidence = bool(ev_ref and (isinstance(ev_ref, (str, dict)) and str(ev_ref).strip()))
        record["workflow_id"] = str(payload.get("workflow_id") or payload.get("run_id") or "")
        record["workflow_name"] = str(payload.get("workflow_name") or payload.get("skill") or "")
        if has_evidence and payload.get("workflow_status", "completed") == "completed":
            record["workflow_status"] = "completed"
            record["outcome"] = "success"
            record["completion_evidence_present"] = True
        elif payload.get("workflow_status") in ("failed", "aborted", "interrupted"):
            record["workflow_status"] = str(payload["workflow_status"])
            record["outcome"] = "failure"
            record["completion_evidence_present"] = has_evidence
        else:
            # Missing independent completion evidence -> stay unknown!
            record["workflow_status"] = "unknown"
            record["outcome"] = "unknown"
            record["completion_evidence_present"] = False

    elif hook_event in ("ResearchObservation", "research_observation"):
        record["event"] = "research_observation"
        record["tool_type"] = str(payload.get("tool_type") or "research_cli")
        record["outcome"] = str(payload.get("outcome") or "unknown")
        record["research_verdict"] = str(payload.get("research_verdict") or "unknown")
        record["workflow_status"] = str(payload.get("workflow_status") or "unknown")
        for opt in ("object_id", "object_version", "context", "goal", "failure_reason", "tool"):
            if opt in payload and payload[opt] is not None:
                record[opt] = payload[opt]

    return record


@contextmanager
def _file_lock(lock_path: Path, timeout_sec: float = 5.0):
    """Cross-platform advisory file lock using fcntl (POSIX) or msvcrt (Windows)."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_sec
    fh = open(lock_path, "a+b")
    locked = False
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out acquiring lock: {lock_path}")
                time.sleep(0.01)
        yield
    finally:
        if locked:
            try:
                if os.name == "nt":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        fh.close()


def _atomic_write_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".tmp.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fp:
            json.dump(obj, fp, ensure_ascii=False, indent=2)
            fp.write("\n")
            fp.flush()
            os.fsync(fp.fileno())
        os.replace(tmp_name, path)
    finally:
        Path(tmp_name).unlink(missing_ok=True)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".tmp.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fp:
            fp.write(text)
            fp.flush()
            os.fsync(fp.fileno())
        os.replace(tmp_name, path)
    finally:
        Path(tmp_name).unlink(missing_ok=True)


def _update_global_summary(global_dir: Path, record: Dict[str, Any]) -> None:
    """Opt-in ONLY anonymized global counters.

    NEVER stores raw args, prompts, commands, paths, project names, session IDs,
    skill free-text, or failure details.
    """
    summary_path = global_dir / "summary.json"
    lock_path = global_dir / ".summary.lock"
    day = str(record.get("ts") or _utc_now())[:10]
    ev_type = str(record.get("event") or "unknown")
    outcome = str(record.get("outcome") or "unknown")
    with _file_lock(lock_path):
        data: Dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "mode": "anonymized_summary_only",
            "days": {},
        }
        if summary_path.is_file():
            try:
                loaded = json.loads(summary_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("days"), dict):
                    data = loaded
            except (OSError, json.JSONDecodeError):
                pass
        bucket = data["days"].setdefault(day, {"events": {}, "outcomes": {}, "total": 0})
        bucket["total"] = int(bucket.get("total", 0)) + 1
        bucket["events"][ev_type] = int(bucket["events"].get(ev_type, 0)) + 1
        bucket["outcomes"][outcome] = int(bucket["outcomes"].get(outcome, 0)) + 1
        _atomic_write_json(summary_path, data)


def append_record(
    project_meta_dir: Path,
    record: Dict[str, Any],
    *,
    global_meta_dir: Optional[Path] = None,
    global_mode: str = "off",
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> Path:
    """Append one record safely under lock, rotating if max_bytes exceeded.

    Global raw event mirroring is disabled by default (`global_mode="off"`).
    Only `global_mode="summary"` writes anonymized aggregate counts.
    """
    project_meta_dir.mkdir(parents=True, exist_ok=True)
    events_path = project_meta_dir / "events.jsonl"
    lock_path = project_meta_dir / ".events.lock"
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
    encoded = line.encode("utf-8")

    with _file_lock(lock_path):
        if max_bytes > 0 and events_path.is_file():
            try:
                size = events_path.stat().st_size
            except OSError:
                size = 0
            if size + len(encoded) > max_bytes and size > 0:
                rotated = project_meta_dir / "events.1.jsonl"
                os.replace(events_path, rotated)
        with open(events_path, "ab") as fp:
            fp.write(encoded)
            fp.flush()
            os.fsync(fp.fileno())

    if global_mode == "summary" and global_meta_dir is not None:
        _update_global_summary(global_meta_dir, record)

    return events_path


def classify_record_outcome(row: Dict[str, Any]) -> str:
    """Return 'success' | 'failure' | 'unknown' | 'observed' for v1 or v2 rows.

    Backwards compatibility:
    - Legacy v1 `skill_invoke` / `codex_call` rows lack `outcome` and `hook_event`,
      and the old logger overwrote `tool_failure` on those tools. Therefore their
      historical outcome is genuinely unrecoverable and MUST stay 'unknown'
      (never backfilled as 'success').
    """
    explicit = row.get("outcome")
    if isinstance(explicit, str) and explicit.lower() in ("success", "failure", "unknown", "observed"):
        return explicit.lower()

    # Check explicit boolean/error indicators (legacy or external wrappers)
    if row.get("success") is False or row.get("ok") is False or row.get("failed") is True or row.get("is_error") is True:
        return "failure"

    for key in ("event", "status", "result", "hook_event_name", "hook_event"):
        val = row.get(key)
        if isinstance(val, str) and val.lower() in _FAILURE_TOKENS:
            return "failure"

    hook_ev = str(row.get("hook_event") or row.get("hook_event_name") or "")
    if hook_ev == "PostToolUse":
        return "success"

    ev = str(row.get("event") or "")
    if ev in ("session_start", "session_end", "user_prompt", "slash_command"):
        return "observed"
    if ev in ("skill_invoke", "codex_call", "mcp_call"):
        # Legacy v1 record with no outcome/hook_event -> failure info may have been lost!
        return "unknown"
    if ev == "PostToolUse":
        # Legacy v1 PostToolUse only survived for non-Skill/non-Codex non-failures
        return "success"

    for key in ("status", "result"):
        val = row.get(key)
        if isinstance(val, str) and val.lower() in _SUCCESS_TOKENS:
            return "success"
    return "unknown"


def _first_nonempty_line_hash(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    try:
        with open(path, "rb") as fp:
            for raw in fp:
                stripped = raw.strip()
                if stripped:
                    return hashlib.sha256(stripped).hexdigest()
    except OSError:
        return None
    return None


def _compute_prefix_anchors(path: Path, byte_offset: int) -> Dict[str, Any]:
    """Compute O(1) triple-anchor digests for [0, byte_offset) to detect rotation,
    truncation, prepending, and mid-file inserted backfills without scanning all bytes.
    """
    if not path.is_file() or byte_offset <= 0:
        return {
            "first_line_sha256": None,
            "mid_offset": 0,
            "mid_chunk_sha256": None,
            "last_chunk_offset": 0,
            "last_chunk_sha256": None,
        }
    with open(path, "rb") as fp:
        first_hash = None
        for raw in fp:
            stripped = raw.strip()
            if stripped:
                first_hash = hashlib.sha256(stripped).hexdigest()
                break
        mid_len = min(256, byte_offset)
        mid_offset = max(0, (byte_offset // 2) - (mid_len // 2))
        fp.seek(mid_offset)
        mid_chunk = fp.read(mid_len)

        last_len = min(256, byte_offset)
        last_offset = byte_offset - last_len
        fp.seek(last_offset)
        last_chunk = fp.read(last_len)

    return {
        "first_line_sha256": first_hash,
        "mid_offset": mid_offset,
        "mid_chunk_sha256": hashlib.sha256(mid_chunk).hexdigest(),
        "last_chunk_offset": last_offset,
        "last_chunk_sha256": hashlib.sha256(last_chunk).hexdigest(),
    }


def _verify_prefix_anchors(path: Path, cursor: Dict[str, Any], file_size: int) -> Tuple[bool, int]:
    """Verify O(1) triple-anchor prefix integrity; returns (matches, anchor_bytes_read)."""
    byte_offset = cursor.get("byte_offset")
    if not isinstance(byte_offset, int) or byte_offset < 0 or byte_offset > file_size:
        return False, 0
    if byte_offset == 0:
        return cursor.get("first_line_sha256") is None, 0

    anchor_bytes = 0
    try:
        with open(path, "rb") as fp:
            first_hash = None
            for raw in fp:
                anchor_bytes += len(raw)
                stripped = raw.strip()
                if stripped:
                    first_hash = hashlib.sha256(stripped).hexdigest()
                    break
            if first_hash != cursor.get("first_line_sha256"):
                return False, anchor_bytes

            mid_off = cursor.get("mid_offset")
            mid_expected = cursor.get("mid_chunk_sha256")
            if isinstance(mid_off, int) and mid_expected:
                mid_len = min(256, byte_offset)
                fp.seek(mid_off)
                mid_chunk = fp.read(mid_len)
                anchor_bytes += len(mid_chunk)
                if hashlib.sha256(mid_chunk).hexdigest() != mid_expected:
                    return False, anchor_bytes

            last_off = cursor.get("last_chunk_offset")
            last_expected = cursor.get("last_chunk_sha256")
            if isinstance(last_off, int) and last_expected:
                last_len = byte_offset - last_off
                fp.seek(last_off)
                last_chunk = fp.read(last_len)
                anchor_bytes += len(last_chunk)
                if hashlib.sha256(last_chunk).hexdigest() != last_expected:
                    return False, anchor_bytes
    except OSError:
        return False, anchor_bytes
    return True, anchor_bytes


def _load_cursor_dedup_keys(meta_dir: Path, cursor: Dict[str, Any]) -> Tuple[set, int]:
    """Load prior dedup keys lazily (separate lightweight text file or inline fallback)."""
    keys_file = meta_dir / ".last_optimize_keys.txt"
    if keys_file.is_file():
        raw = keys_file.read_bytes()
        return set(raw.decode("utf-8", errors="replace").splitlines()), len(raw)
    inline = cursor.get("seen_dedup_keys")
    if isinstance(inline, list):
        return set(inline), 0
    return set(), 0


def read_jsonl_resilient(
    path: Path,
    *,
    start_offset: int = 0,
) -> Tuple[List[Dict[str, Any]], int, int, int]:
    """Read JSONL rows starting at byte `start_offset`.

    Returns `(rows, corrupted_lines, lines_seen, end_offset)`.
    Tolerates empty files, blank lines, and truncated/malformed JSON lines.
    """
    if not path.is_file():
        return [], 0, 0, 0
    rows: List[Dict[str, Any]] = []
    corrupted = 0
    lines_seen = 0
    with open(path, "rb") as fp:
        if start_offset > 0:
            fp.seek(start_offset)
        for raw_line in fp:
            lines_seen += 1
            text = raw_line.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                obj = json.loads(text)
            except json.JSONDecodeError:
                corrupted += 1
                continue
            if not isinstance(obj, dict):
                corrupted += 1
                continue
            rows.append(obj)
        end_offset = fp.tell()
    return rows, corrupted, lines_seen, end_offset


def _load_cursor(meta_dir: Path) -> Dict[str, Any]:
    """Load structured cursor if present, else fall back to legacy .last_optimize."""
    cursor_file = meta_dir / ".last_optimize_cursor.json"
    if cursor_file.is_file():
        try:
            data = json.loads(cursor_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data["cursor_kind"] = "structured"
                return data
        except (OSError, json.JSONDecodeError):
            pass

    legacy_file = meta_dir / ".last_optimize"
    if legacy_file.is_file():
        try:
            ts_str = legacy_file.read_text(encoding="utf-8").strip()
            if ts_str:
                return {"cursor_kind": "legacy_ts", "ts": ts_str}
        except OSError:
            pass
    return {"cursor_kind": "none"}


def _empty_counters() -> Dict[str, Any]:
    return {
        "events_total": 0,
        "skill_attempts": 0,
        "skill_successes": 0,
        "skill_failures": 0,
        "skill_unknown": 0,
        "mcp_attempts": 0,
        "mcp_successes": 0,
        "mcp_failures": 0,
        "mcp_unknown": 0,
        "tool_failures_total": 0,
        "workflow_complete_events": 0,
        "workflow_failed_events": 0,
        "workflow_unknown_events": 0,
        "sessions": 0,
        "corrupted_lines": 0,
        "duplicate_deliveries_ignored": 0,
        "research_verdicts": {},
        "failures_by_tool": {},
        "failures_by_skill": {},
        "successes_by_skill": {},
    }


def _accumulate_rows(
    rows: Iterable[Dict[str, Any]],
    counters: Dict[str, Any],
    seen_dedup_keys: set,
    latest_model_holder: List[str],
) -> None:
    for row in rows:
        dkey = row.get("dedup_key")
        if isinstance(dkey, str) and dkey:
            if dkey in seen_dedup_keys:
                counters["duplicate_deliveries_ignored"] += 1
                continue
            seen_dedup_keys.add(dkey)

        counters["events_total"] += 1
        ev = str(row.get("event") or "")
        tool_name = str(row.get("tool") or row.get("tool_name") or "")
        tool_type = str(row.get("tool_type") or _classify_tool_type(tool_name) if tool_name else "")
        outcome = classify_record_outcome(row)

        if ev == "session_start":
            counters["sessions"] += 1
            m = str(row.get("model") or "").strip()
            if m:
                latest_model_holder[0] = m

        if ev == "skill_invoke" or tool_name == "Skill":
            skill_name = str(row.get("skill") or "unknown")
            counters["skill_attempts"] += 1
            if outcome == "success":
                counters["skill_successes"] += 1
                counters["successes_by_skill"][skill_name] = counters["successes_by_skill"].get(skill_name, 0) + 1
            elif outcome == "failure":
                counters["skill_failures"] += 1
                counters["tool_failures_total"] += 1
                counters["failures_by_skill"][skill_name] = counters["failures_by_skill"].get(skill_name, 0) + 1
                tkey = tool_name or "Skill"
                counters["failures_by_tool"][tkey] = counters["failures_by_tool"].get(tkey, 0) + 1
            else:
                counters["skill_unknown"] += 1

        elif ev in ("codex_call", "mcp_call") or tool_type == "mcp":
            counters["mcp_attempts"] += 1
            if outcome == "success":
                counters["mcp_successes"] += 1
            elif outcome == "failure":
                counters["mcp_failures"] += 1
                counters["tool_failures_total"] += 1
                tkey = tool_name or ev or "mcp"
                counters["failures_by_tool"][tkey] = counters["failures_by_tool"].get(tkey, 0) + 1
            else:
                counters["mcp_unknown"] += 1

        elif outcome == "failure" or ev == "tool_failure":
            counters["tool_failures_total"] += 1
            tkey = tool_name or ev or "unknown"
            counters["failures_by_tool"][tkey] = counters["failures_by_tool"].get(tkey, 0) + 1

        if ev == "workflow_complete":
            wf = str(row.get("workflow_status") or "unknown")
            if wf == "completed" and row.get("completion_evidence_present") is True:
                counters["workflow_complete_events"] += 1
            elif wf in ("failed", "aborted", "interrupted"):
                counters["workflow_failed_events"] += 1
            else:
                counters["workflow_unknown_events"] += 1

        rv = row.get("research_verdict")
        if isinstance(rv, str) and rv and rv != "unknown":
            counters["research_verdicts"][rv] = counters["research_verdicts"].get(rv, 0) + 1


def _row_after_legacy_ts(row: Dict[str, Any], cursor_dt: datetime) -> bool:
    row_dt = parse_ts(row.get("ts"))
    if row_dt is None:
        return False
    return row_dt > cursor_dt


def summarize_meta(
    meta_dir: Path,
    *,
    use_incremental: bool = True,
) -> Dict[str, Any]:
    """Summarize `.aris/meta/events.jsonl` with full accounting separation.

    When `use_incremental=True` and a valid structured cursor matches the current
    file's first-line fingerprint and size >= byte_offset, `since_last` reads ONLY
    the appended tail bytes while preserving exact output parity with full scan.
    Rotation, truncation, or backfill automatically falls back to full scan.
    """
    events_path = meta_dir / "events.jsonl"
    cursor = _load_cursor(meta_dir)
    last_model_file = meta_dir / ".last_optimize_model"
    last_model = ""
    if last_model_file.is_file():
        try:
            last_model = last_model_file.read_text(encoding="utf-8").strip()
        except OSError:
            last_model = ""

    since_counters = _empty_counters()
    all_counters = _empty_counters()
    latest_model = [""]
    bytes_read = 0
    scan_mode = "full"

    if events_path.is_file():
        file_size = events_path.stat().st_size
        can_incremental = False
        start_offset = 0
        anchor_bytes_read = 0
        if (
            use_incremental
            and cursor.get("cursor_kind") == "structured"
            and isinstance(cursor.get("all_counters"), dict)
        ):
            ok_anchor, anchor_bytes_read = _verify_prefix_anchors(events_path, cursor, file_size)
            if ok_anchor:
                can_incremental = True
                start_offset = cursor["byte_offset"]
                all_counters = json.loads(json.dumps(cursor["all_counters"]))
                if cursor.get("model_at_cursor"):
                    latest_model[0] = str(cursor["model_at_cursor"])

        if can_incremental:
            scan_mode = "incremental"
            tail_rows, tail_corrupt, _, end_offset = read_jsonl_resilient(events_path, start_offset=start_offset)
            bytes_read = anchor_bytes_read + (end_offset - start_offset)
            since_counters["corrupted_lines"] = tail_corrupt
            all_counters["corrupted_lines"] = int(all_counters.get("corrupted_lines", 0)) + tail_corrupt
            # Load prior dedup keys ONLY if tail actually contains keyed rows
            if any(isinstance(r.get("dedup_key"), str) and r["dedup_key"] for r in tail_rows):
                prior_seen_keys, keys_bytes = _load_cursor_dedup_keys(meta_dir, cursor)
                bytes_read += keys_bytes
            else:
                prior_seen_keys = set()
            seen_for_all = set(prior_seen_keys)
            _accumulate_rows(tail_rows, all_counters, seen_for_all, latest_model)
            seen_for_since = set(prior_seen_keys)
            model_dummy = [latest_model[0]]
            _accumulate_rows(tail_rows, since_counters, seen_for_since, model_dummy)
            if model_dummy[0]:
                latest_model[0] = model_dummy[0]
        else:
            scan_mode = "full"
            all_rows, corrupt, _, end_offset = read_jsonl_resilient(events_path, start_offset=0)
            bytes_read = end_offset
            all_counters["corrupted_lines"] = corrupt
            seen_all: set = set()
            _accumulate_rows(all_rows, all_counters, seen_all, latest_model)

            ckind = cursor.get("cursor_kind")
            if ckind == "none":
                since_counters = json.loads(json.dumps(all_counters))
            elif ckind == "structured":
                # Rotation or backfill occurred: use last_event_id if present in file, else timestamp
                anchor_id = cursor.get("last_event_id")
                anchor_idx = None
                if anchor_id:
                    for idx, row in enumerate(all_rows):
                        if row.get("event_id") == anchor_id:
                            anchor_idx = idx
                if anchor_idx is not None:
                    prior_keys = {
                        r["dedup_key"] for r in all_rows[: anchor_idx + 1]
                        if isinstance(r.get("dedup_key"), str) and r["dedup_key"]
                    }
                    model_dummy = [latest_model[0]]
                    _accumulate_rows(all_rows[anchor_idx + 1 :], since_counters, prior_keys, model_dummy)
                else:
                    # Rotated file: all rows in the fresh file are new relative to rotated-out anchor
                    cursor_dt = parse_ts(cursor.get("ts"))
                    filtered = [
                        r for r in all_rows
                        if cursor_dt is None or _row_after_legacy_ts(r, cursor_dt)
                    ]
                    model_dummy = [latest_model[0]]
                    _accumulate_rows(filtered, since_counters, set(), model_dummy)
            elif ckind == "legacy_ts":
                cursor_dt = parse_ts(cursor.get("ts"))
                if cursor_dt is not None:
                    prior_rows = [r for r in all_rows if not _row_after_legacy_ts(r, cursor_dt)]
                    later_rows = [r for r in all_rows if _row_after_legacy_ts(r, cursor_dt)]
                    prior_keys = {
                        r["dedup_key"] for r in prior_rows
                        if isinstance(r.get("dedup_key"), str) and r["dedup_key"]
                    }
                    model_dummy = [latest_model[0]]
                    _accumulate_rows(later_rows, since_counters, prior_keys, model_dummy)
                else:
                    since_counters = json.loads(json.dumps(all_counters))

    current_model = latest_model[0]
    model_changed = bool(current_model and last_model and current_model != last_model)
    usage_reminder = since_counters["skill_successes"] >= USAGE_REMINDER_THRESHOLD

    wf_complete: Any = (
        since_counters["workflow_complete_events"]
        if (since_counters["workflow_complete_events"] > 0 or since_counters["workflow_failed_events"] > 0)
        else "unknown"
    )
    wf_complete_all: Any = (
        all_counters["workflow_complete_events"]
        if (all_counters["workflow_complete_events"] > 0 or all_counters["workflow_failed_events"] > 0)
        else "unknown"
    )

    diagnostic_reasons: List[str] = []
    if since_counters["skill_failures"] > 0:
        diagnostic_reasons.append(
            f"{since_counters['skill_failures']} explicit skill failure(s) since last optimization"
        )
    if since_counters["mcp_failures"] > 0:
        diagnostic_reasons.append(
            f"{since_counters['mcp_failures']} explicit MCP failure(s) since last optimization"
        )
    if since_counters["tool_failures_total"] > (since_counters["skill_failures"] + since_counters["mcp_failures"]):
        other_fail = since_counters["tool_failures_total"] - since_counters["skill_failures"] - since_counters["mcp_failures"]
        diagnostic_reasons.append(f"{other_fail} other tool failure(s) since last optimization")
    if since_counters["skill_unknown"] > 0 or since_counters["mcp_unknown"] > 0:
        diagnostic_reasons.append(
            f"legacy/unknown outcomes present (skill_unknown={since_counters['skill_unknown']}, "
            f"mcp_unknown={since_counters['mcp_unknown']}); not counted as successes"
        )
    if all_counters["corrupted_lines"] > 0:
        diagnostic_reasons.append(f"{all_counters['corrupted_lines']} malformed/truncated JSONL line(s) skipped")

    return {
        "schema_version": SCHEMA_VERSION,
        "events_file_exists": events_path.is_file(),
        "scan_mode": scan_mode,
        "bytes_read": bytes_read,
        "cursor_kind": cursor.get("cursor_kind", "none"),
        "all_time": {
            **all_counters,
            "complete_workflows": wf_complete_all,
        },
        "since_last_optimize": {
            **since_counters,
            "complete_workflows": wf_complete,
        },
        "model": {
            "last_optimize_model": last_model or None,
            "current_model": current_model or None,
            "changed": model_changed,
        },
        # Strictly separated three-way judgments:
        "judgments": {
            "usage_reminder": usage_reminder,
            "model_reminder": model_changed,
            "diagnostic_alert": bool(diagnostic_reasons),
            "diagnostic_reasons": diagnostic_reasons,
            "data_sufficiency": {
                "usage_threshold_met": usage_reminder,
                "explicit_skill_successes_since_last": since_counters["skill_successes"],
                "complete_workflows_since_last": wf_complete,
                "complete_workflow_evidence_present": wf_complete != "unknown",
            },
            # Event logs / usage reminders NEVER authorize promotion!
            "promotion_authorized": False,
        },
    }


def format_readiness_advisory(summary: Dict[str, Any]) -> str:
    """Emit SessionEnd stdout reminders ONLY for usage (>=5 explicit successes) or model bump.

    Explicit failures enter `summary['judgments']['diagnostic_reasons']` for
    /meta-optimize diagnostics and do NOT fire the usage-volume reminder.
    """
    lines: List[str] = []
    judgments = summary["judgments"]
    since = summary["since_last_optimize"]
    if judgments["usage_reminder"]:
        wf = since["complete_workflows"]
        wf_note = f"complete workflow runs: {wf}"
        lines.append(
            f"📊 ARIS has logged {since['skill_successes']} successful skill invocations "
            f"since last optimization ({wf_note}). Run /meta-optimize to review usage and diagnostics."
        )
    if judgments["model_reminder"]:
        m = summary["model"]
        lines.append(
            f"🔁 Model changed since last optimization ({m['last_optimize_model']} → {m['current_model']}). "
            f"Run /meta-optimize — a model bump makes existing scaffolding a deletion candidate (harness diet)."
        )
    return "\n".join(lines)


def mark_optimized(meta_dir: Path, *, ts: Optional[str] = None) -> Dict[str, Any]:
    """Record post-/meta-optimize cursor (both structured and legacy-compatible)."""
    meta_dir.mkdir(parents=True, exist_ok=True)
    events_path = meta_dir / "events.jsonl"
    now_ts = ts or _utc_now()
    summary = summarize_meta(meta_dir, use_incremental=False)

    last_event_id = None
    seen_keys: List[str] = []
    byte_offset = 0
    anchors = {
        "first_line_sha256": None,
        "mid_offset": 0,
        "mid_chunk_sha256": None,
        "last_chunk_offset": 0,
        "last_chunk_sha256": None,
    }
    if events_path.is_file():
        rows, _, _, byte_offset = read_jsonl_resilient(events_path, start_offset=0)
        anchors = _compute_prefix_anchors(events_path, byte_offset)
        if rows:
            last_event_id = rows[-1].get("event_id")
        seen_set = []
        seen_lookup = set()
        for r in rows:
            dk = r.get("dedup_key")
            if isinstance(dk, str) and dk and dk not in seen_lookup:
                seen_lookup.add(dk)
                seen_set.append(dk)
        seen_keys = seen_set

    current_model = summary["model"]["current_model"]
    all_counters_clean = {k: v for k, v in summary["all_time"].items() if k != "complete_workflows"}
    cursor_doc = {
        "schema_version": SCHEMA_VERSION,
        "ts": now_ts,
        "last_event_id": last_event_id,
        "byte_offset": byte_offset,
        **anchors,
        "model_at_cursor": current_model,
        "all_counters": all_counters_clean,
        "dedup_keys_count": len(seen_keys),
    }
    _atomic_write_text(meta_dir / ".last_optimize", now_ts + "\n")
    _atomic_write_text(meta_dir / ".last_optimize_keys.txt", ("\n".join(seen_keys) + "\n") if seen_keys else "")
    _atomic_write_json(meta_dir / ".last_optimize_cursor.json", cursor_doc)
    if current_model:
        _atomic_write_text(meta_dir / ".last_optimize_model", current_model + "\n")
    return cursor_doc


def _resolve_meta_dirs(project_dir: Optional[str]) -> Tuple[Path, Path]:
    proj = Path(project_dir or os.environ.get("CLAUDE_PROJECT_DIR") or ".")
    home = Path(os.environ.get("HOME") or os.environ.get("USERPROFILE") or Path.home())
    return proj / ".aris" / "meta", home / ".aris" / "meta"


def _cmd_log(args: argparse.Namespace) -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return 0
    if not isinstance(payload, dict):
        return 0

    project_meta, global_meta = _resolve_meta_dirs(args.project)
    verbose = bool(args.verbose or os.environ.get("ARIS_META_LOG_VERBOSE", "0") == "1")
    global_mode = (args.global_mode or os.environ.get("ARIS_META_GLOBAL_MODE") or "off").strip().lower()
    if global_mode not in ("off", "summary"):
        global_mode = "off"
    max_bytes = int(os.environ.get("ARIS_META_MAX_BYTES", str(DEFAULT_MAX_BYTES)))
    source_origin = args.source_origin or os.environ.get("ARIS_EVENT_SOURCE") or "claude_hook"

    record = build_record(payload, source_origin=source_origin, verbose=verbose)
    append_record(
        project_meta,
        record,
        global_meta_dir=global_meta,
        global_mode=global_mode,
        max_bytes=max_bytes,
    )
    return 0


def _cmd_check_ready(args: argparse.Namespace) -> int:
    project_meta, _ = _resolve_meta_dirs(args.project)
    if not (project_meta / "events.jsonl").is_file():
        if args.json:
            print(json.dumps(summarize_meta(project_meta), ensure_ascii=False, indent=2))
        return 0
    summary = summarize_meta(project_meta, use_incremental=not args.full_scan)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    if args.diagnostics:
        j = summary["judgments"]
        s = summary["since_last_optimize"]
        print(
            f"events={s['events_total']} skill_attempts={s['skill_attempts']} "
            f"skill_ok={s['skill_successes']} skill_fail={s['skill_failures']} "
            f"skill_unknown={s['skill_unknown']} mcp_fail={s['mcp_failures']} "
            f"complete_workflows={s['complete_workflows']} "
            f"usage_reminder={j['usage_reminder']} diagnostic_alert={j['diagnostic_alert']} "
            f"promotion_authorized={j['promotion_authorized']}"
        )
        for reason in j["diagnostic_reasons"]:
            print(f"  [diagnostic] {reason}")
        return 0
    advisory = format_readiness_advisory(summary)
    if advisory:
        print(advisory)
    return 0


def _cmd_summarize(args: argparse.Namespace) -> int:
    project_meta, _ = _resolve_meta_dirs(args.project)
    summary = summarize_meta(project_meta, use_incremental=not args.full_scan)
    if args.format == "json":
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    all_t = summary["all_time"]
    since = summary["since_last_optimize"]
    judg = summary["judgments"]
    print(
        f"📊 Event log ({summary['scan_mode']} scan, {summary['bytes_read']} bytes read): "
        f"all_events={all_t['events_total']}, sessions={all_t['sessions']}, "
        f"corrupted_lines={all_t['corrupted_lines']}, duplicates_ignored={all_t['duplicate_deliveries_ignored']}"
    )
    print(
        f"   Since last optimize: skill_attempts={since['skill_attempts']} "
        f"(success={since['skill_successes']}, failure={since['skill_failures']}, unknown={since['skill_unknown']}), "
        f"mcp_attempts={since['mcp_attempts']} "
        f"(success={since['mcp_successes']}, failure={since['mcp_failures']}, unknown={since['mcp_unknown']}), "
        f"complete_workflows={since['complete_workflows']}"
    )
    print(
        f"   Judgments: usage_reminder={judg['usage_reminder']}, "
        f"model_reminder={judg['model_reminder']}, "
        f"diagnostic_alert={judg['diagnostic_alert']}, "
        f"promotion_authorized={judg['promotion_authorized']}"
    )
    if judg["diagnostic_reasons"]:
        for r in judg["diagnostic_reasons"]:
            print(f"   ⚠️  Diagnostic: {r}")
    return 0


def _cmd_mark_optimized(args: argparse.Namespace) -> int:
    project_meta, _ = _resolve_meta_dirs(args.project)
    doc = mark_optimized(project_meta, ts=args.ts)
    print(json.dumps(doc, ensure_ascii=False, indent=2))
    return 0


def _cmd_replay(args: argparse.Namespace) -> int:
    """Replay a JSONL file of hook payloads locally (for hosts without native Claude hooks)."""
    project_meta, global_meta = _resolve_meta_dirs(args.project)
    verbose = bool(args.verbose)
    global_mode = (args.global_mode or "off").strip().lower()
    src = Path(args.input_jsonl)
    replayed = 0
    skipped = 0
    for line in src.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            skipped += 1
            continue
        if not isinstance(payload, dict):
            skipped += 1
            continue
        rec = build_record(payload, source_origin=args.source_origin, verbose=verbose)
        append_record(project_meta, rec, global_meta_dir=global_meta, global_mode=global_mode)
        replayed += 1
    summary = summarize_meta(project_meta, use_incremental=False)
    print(json.dumps({
        "replayed": replayed,
        "skipped_invalid": skipped,
        "host_mode": "local_jsonl_replay",
        "advisory": format_readiness_advisory(summary),
        "summary": summary,
    }, ensure_ascii=False, indent=2))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="ARIS Workflow M event store & readiness checker.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_log = sub.add_parser("log", help="Read one hook JSON payload from stdin and append minimized event.")
    p_log.add_argument("--project", default=None)
    p_log.add_argument("--source-origin", default=None)
    p_log.add_argument("--global-mode", choices=("off", "summary"), default=None)
    p_log.add_argument("--verbose", action="store_true")

    p_chk = sub.add_parser("check-ready", help="Check readiness reminder (usage >=5 explicit successes or model bump).")
    p_chk.add_argument("--project", default=None)
    p_chk.add_argument("--json", action="store_true")
    p_chk.add_argument("--diagnostics", action="store_true")
    p_chk.add_argument("--full-scan", action="store_true")

    p_sum = sub.add_parser("summarize", help="Summarize event log with separated accounting dimensions.")
    p_sum.add_argument("--project", default=None)
    p_sum.add_argument("--format", choices=("text", "json"), default="text")
    p_sum.add_argument("--full-scan", action="store_true")

    p_mk = sub.add_parser("mark-optimized", help="Record post-/meta-optimize cursor & model.")
    p_mk.add_argument("--project", default=None)
    p_mk.add_argument("--ts", default=None)

    p_rep = sub.add_parser("replay", help="Replay hook JSONL payloads locally without native Claude hooks.")
    p_rep.add_argument("input_jsonl")
    p_rep.add_argument("--project", default=None)
    p_rep.add_argument("--source-origin", default="local_replay")
    p_rep.add_argument("--global-mode", choices=("off", "summary"), default="off")
    p_rep.add_argument("--verbose", action="store_true")

    args = ap.parse_args(argv)
    handlers = {
        "log": _cmd_log,
        "check-ready": _cmd_check_ready,
        "summarize": _cmd_summarize,
        "mark-optimized": _cmd_mark_optimized,
        "replay": _cmd_replay,
    }
    return handlers[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
