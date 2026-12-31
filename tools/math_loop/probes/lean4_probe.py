#!/usr/bin/env python3
"""Lean 4 single-claim compilation & axiom audit probe for `math_loop` (Protocol v1).

Pure Python standard library calling `lake env lean` (when `project_dir` is given)
or `lean` directly.

Epistemic contract:
  - Exit 0 + `LEAN_TYPECHECK_PASSED` is a compiler + axiom receipt ONLY.
  - It ALWAYS outputs `semantic_review: "PENDING"` and `proof_verdict: null`,
    because typechecking a Lean file does not automatically guarantee semantic
    alignment with the informal mathematical claim.
  - Exit 1 reports `LEAN_SORRY_DETECTED`, `LEAN_DISALLOWED_AXIOM`, or `LEAN_TYPECHECK_FAILED`.
  - Exit 2 reports `INPUT_ERROR` (e.g., missing `lean`/`lake` toolchain or invalid input).
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.math_loop.probes.protocol import (  # noqa: E402
    emit_input_error,
    emit_result,
    file_sha256,
    load_probe_input,
)

DEFAULT_ALLOWED_AXIOMS = ("propext", "Classical.choice", "Quot.sound")
_DECL_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_'.]*$")
_AXIOMS_LIST_RE = re.compile(r"depends on axioms:\s*\[([^\]]*)\]")
_AXIOMS_NONE_RE = re.compile(r"does not depend on any axioms")


def strip_lean_comments(source: str) -> str:
    """Remove Lean `--` line comments and nested `/- ... -/` block comments."""
    out: list[str] = []
    i = 0
    n = len(source)
    depth = 0
    in_string = False
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if depth > 0:
            if ch == "/" and nxt == "-":
                depth += 1
                i += 2
            elif ch == "-" and nxt == "/":
                depth -= 1
                i += 2
            else:
                if ch == "\n":
                    out.append("\n")
                i += 1
            continue
        if in_string:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
        elif ch == "-" and nxt == "-":
            while i < n and source[i] != "\n":
                i += 1
        elif ch == "/" and nxt == "-":
            depth = 1
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def find_forbidden_tactics(source: str) -> list[str]:
    clean = strip_lean_comments(source)
    hits: list[str] = []
    for tok in ("sorry", "admit"):
        if re.search(rf"\b{tok}\b", clean):
            hits.append(tok)
    return hits


def parse_axioms(output: str) -> list[str] | None:
    if _AXIOMS_NONE_RE.search(output):
        return []
    m = _AXIOMS_LIST_RE.search(output)
    if not m:
        return None
    raw = m.group(1).strip()
    if not raw:
        return []
    return [tok.strip() for tok in raw.split(",") if tok.strip()]


def _find_binary(explicit: str | None, default_name: str) -> str | None:
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return str(p)
        found = shutil.which(explicit)
        if found:
            return found
        return None
    found = shutil.which(default_name)
    if found:
        return found
    elan_bin = Path.home() / ".elan" / "bin" / (default_name + (".exe" if os.name == "nt" else ""))
    if elan_bin.is_file():
        return str(elan_bin)
    return None


def _run_typecheck(params: dict[str, Any]) -> tuple[str, int, dict[str, Any]]:
    source_file = params.get("file")
    inline_code = params.get("code")
    if bool(source_file) == bool(inline_code):
        raise ValueError("provide exactly one of 'file' or 'code'")

    if source_file:
        src_path = Path(str(source_file)).resolve()
        if not src_path.is_file():
            raise ValueError(f"Lean source file not found: {src_path}")
        source_text = src_path.read_text(encoding="utf-8")
    else:
        src_path = None
        source_text = str(inline_code)

    source_sha = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
    target_decl = params.get("target_decl")
    if target_decl is not None:
        target_decl = str(target_decl).strip()
        if not _DECL_RE.fullmatch(target_decl):
            raise ValueError(f"invalid Lean declaration name: {target_decl!r}")

    allowed_axioms = list(params.get("allowed_axioms", DEFAULT_ALLOWED_AXIOMS))
    timeout = float(params.get("timeout", 60.0))
    if timeout <= 0 or timeout > 600:
        raise ValueError("timeout must be in (0, 600]")

    # 1. Static sorry/admit check before running compiler
    forbidden = find_forbidden_tactics(source_text)
    if forbidden:
        return (
            "LEAN_SORRY_DETECTED",
            1,
            {
                "source_sha256": source_sha,
                "source_file": str(src_path) if src_path else None,
                "forbidden_tokens": forbidden,
                "reason": "Source contains incomplete proof placeholder(s).",
            },
        )

    project_dir = params.get("project_dir")
    if project_dir:
        proj_path = Path(str(project_dir)).resolve()
        if not proj_path.is_dir():
            raise ValueError(f"Lean project_dir does not exist: {proj_path}")
        binary = _find_binary(params.get("lake_bin"), "lake")
        if not binary:
            raise ValueError("Lean 4 toolchain ('lake') not found on PATH; set 'lake_bin' or install elan/lake")
        cmd_prefix = [binary, "env", "lean"]
        run_cwd = str(proj_path)
    else:
        binary = _find_binary(params.get("lean_bin"), "lean")
        if not binary:
            raise ValueError("Lean 4 compiler ('lean') not found on PATH; set 'lean_bin' or install elan/lean")
        cmd_prefix = [binary]
        run_cwd = None

    # Build a temporary file so `#print axioms` never mutates user files.
    with tempfile.TemporaryDirectory() as tmpdir:
        check_file = Path(tmpdir) / (src_path.name if src_path else "CheckClaim.lean")
        body = source_text
        if target_decl:
            body = body.rstrip() + f"\n\n#print axioms {target_decl}\n"
        check_file.write_text(body, encoding="utf-8")

        try:
            proc = subprocess.run(
                [*cmd_prefix, str(check_file)],
                cwd=run_cwd or tmpdir,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            return (
                "LEAN_TYPECHECK_FAILED",
                1,
                {
                    "source_sha256": source_sha,
                    "source_file": str(src_path) if src_path else None,
                    "target_decl": target_decl,
                    "reason": f"Lean compiler timed out after {timeout}s",
                    "stderr": (exc.stderr or "")[:1000] if isinstance(exc.stderr, str) else "",
                },
            )

    combined = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    combined_trim = combined.strip()[:4000]

    if "declaration uses 'sorry'" in combined or "uses 'sorry'" in combined:
        return (
            "LEAN_SORRY_DETECTED",
            1,
            {
                "source_sha256": source_sha,
                "source_file": str(src_path) if src_path else None,
                "target_decl": target_decl,
                "diagnostics": combined_trim,
            },
        )

    if proc.returncode != 0:
        return (
            "LEAN_TYPECHECK_FAILED",
            1,
            {
                "source_sha256": source_sha,
                "source_file": str(src_path) if src_path else None,
                "target_decl": target_decl,
                "compiler_returncode": proc.returncode,
                "diagnostics": combined_trim,
            },
        )

    axioms = parse_axioms(combined) if target_decl else None
    if target_decl and axioms is None:
        return (
            "LEAN_TYPECHECK_FAILED",
            1,
            {
                "source_sha256": source_sha,
                "source_file": str(src_path) if src_path else None,
                "target_decl": target_decl,
                "reason": "Compiler succeeded but '#print axioms' did not report axioms for target_decl.",
                "diagnostics": combined_trim,
            },
        )

    if axioms is not None:
        disallowed = [ax for ax in axioms if ax not in allowed_axioms]
        if disallowed:
            return (
                "LEAN_DISALLOWED_AXIOM",
                1,
                {
                    "source_sha256": source_sha,
                    "source_file": str(src_path) if src_path else None,
                    "target_decl": target_decl,
                    "axioms": axioms,
                    "allowed_axioms": allowed_axioms,
                    "disallowed_axioms": disallowed,
                    "diagnostics": combined_trim,
                },
            )

    return (
        "LEAN_TYPECHECK_PASSED",
        0,
        {
            "source_sha256": source_sha,
            "source_file": str(src_path) if src_path else None,
            "project_dir": str(project_dir) if project_dir else None,
            "target_decl": target_decl,
            "axioms": axioms,
            "allowed_axioms": allowed_axioms,
            "diagnostics": combined_trim,
            "note": "Lean typecheck receipt only; semantic alignment with the original math claim still requires independent review (proof_verdict=null).",
        },
    )


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        return emit_input_error("usage: lean4_probe.py typecheck <input.json>")
    action, data_path = args
    if action != "typecheck":
        return emit_input_error(f"unknown lean4 probe action: {action}")
    try:
        data, input_hash = load_probe_input(data_path)
        params = data.get("params") if isinstance(data.get("params"), dict) else data
        status, rc, details = _run_typecheck(params)
    except (OSError, KeyError, ValueError, TypeError) as exc:
        return emit_input_error(str(exc))

    return emit_result(
        status,
        action=action,
        goal=data["goal"],
        context=data["context"],
        input_sha256=input_hash,
        script_sha256=file_sha256(__file__),
        details=details,
        returncode=rc,
        probe="lean4",
    )


if __name__ == "__main__":
    raise SystemExit(main())
