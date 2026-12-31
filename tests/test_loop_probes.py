"""Tests for general `math_loop` Probe Protocol v1 (SymPy, Numeric, Lean 4) and CLI integration."""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import subprocess
import sys

import pytest

from tools.math_loop.observations import Probe
from tools.math_loop.probes import list_probes
from tools.math_loop.probes.lean4_probe import find_forbidden_tactics, parse_axioms, strip_lean_comments
from tools.math_loop.session import Session

REPO_ROOT = Path(__file__).resolve().parents[1]
DRIVER = REPO_ROOT / "tools" / "aris_math.py"


def _make_general_session(tmp_path: Path, run_id: str = "opt", ctx: str = "Opt@1", goal: str = "T@1") -> Session:
    session = Session(tmp_path, run_id)
    session.start(
        ctx,
        goal,
        [
            {"id": ctx, "ctx": ctx, "kind": "context", "name": "optimization", "logic": "classical",
             "assumptions": ["x, y in R", "x + y >= 1"]},
            {"id": goal, "ctx": ctx, "kind": "goal", "name": "claim", "statement": "Check claim via probes"},
        ],
        max_steps=8,
    )
    return session


def _write_json(path: Path, obj: dict) -> Path:
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return path


def _make_mock_lean(tmp_path: Path, name: str, stdout_text: str, returncode: int = 0) -> Path:
    """Create a cross-platform mock `lean` binary for deterministic offline testing."""
    py_script = tmp_path / f"{name}.py"
    py_script.write_text(
        f"import sys\nsys.stdout.write({stdout_text!r})\nsys.exit({returncode})\n",
        encoding="utf-8",
    )
    if os.name == "nt":
        wrapper = tmp_path / f"{name}.cmd"
        wrapper.write_text(f'@echo off\n"{sys.executable}" "{py_script}" %*\n', encoding="utf-8")
    else:
        wrapper = tmp_path / name
        wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{py_script}" "$@"\n', encoding="utf-8")
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
    return wrapper


def test_sympy_probe_actions_and_injection_guard(tmp_path: Path) -> None:
    os.environ.setdefault("MPMATH_NOGMPY", "1")
    os.environ.setdefault("SYMPY_GROUND_TYPES", "python")
    pytest.importorskip("sympy")
    session = _make_general_session(tmp_path, "sympy-run")

    # 1. Valid symbolic identity
    p1 = _write_json(tmp_path / "id_ok.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {"symbols": {"x": {"real": True}}, "lhs": "sin(x)^2 + cos(x)^2", "rhs": "1"},
    })
    st = session.run(Probe.from_builtin("sympy", "identity", p1), limit=1)
    assert st["proof_verdict"] is None
    assert st["events"][-1]["classification"] == "check_completed"
    assert st["events"][-1]["detail"] == "SYMBOLIC_IDENTITY_HOLDS"

    # 2. False identity disproved numerically
    p2 = _write_json(tmp_path / "id_bad.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {"symbols": {"x": {"positive": True}, "y": {"positive": True}}, "lhs": "(x + y)^2", "rhs": "x^2 + y^2"},
    })
    st = session.run(Probe.from_builtin("sympy", "identity", p2), limit=1)
    assert st["events"][-1]["classification"] == "negative_finding"
    assert st["events"][-1]["detail"] == "SYMBOLIC_COUNTEREXAMPLE_FOUND"
    assert st["history"][-1]["artifact"]["report"]["details"]["witness"]["diff_magnitude"] > 0

    # 3. Derivative verification and mismatch
    p3 = _write_json(tmp_path / "deriv_ok.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {"symbols": ["x"], "expr": "exp(x^2)", "var": "x", "expected": "2*x*exp(x^2)"},
    })
    st = session.run(Probe.from_builtin("sympy", "derivative", p3), limit=1)
    assert st["events"][-1]["detail"] == "SYMBOLIC_DERIVATIVE_VERIFIED"

    p4 = _write_json(tmp_path / "deriv_bad.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {"symbols": ["x"], "expr": "exp(x^2)", "var": "x", "expected": "exp(x^2)"},
    })
    st = session.run(Probe.from_builtin("sympy", "derivative", p4), limit=1)
    assert st["events"][-1]["classification"] == "negative_finding"
    assert st["events"][-1]["detail"] == "SYMBOLIC_DERIVATIVE_MISMATCH"

    # 4. Limit and series
    p5 = _write_json(tmp_path / "lim_ok.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {"symbols": ["x"], "expr": "sin(x)/x", "var": "x", "point": "0", "expected": "1"},
    })
    st = session.run(Probe.from_builtin("sympy", "limit", p5), limit=1)
    assert st["events"][-1]["detail"] == "SYMBOLIC_LIMIT_VERIFIED"

    p6 = _write_json(tmp_path / "ser_ok.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {"symbols": ["x"], "expr": "exp(x)", "var": "x", "point": "0", "order": 4, "expected": "1 + x + x^2/2 + x^3/6"},
    })
    st = session.run(Probe.from_builtin("sympy", "series", p6), limit=1)
    assert st["events"][-1]["detail"] == "SYMBOLIC_SIMPLIFIED"

    # 5. Injection guard rejects arbitrary Python calls cleanly as input_invalid
    p7 = _write_json(tmp_path / "inject.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {"lhs": "__import__('os').system('echo bad')", "rhs": "0"},
    })
    st = session.run(Probe.from_builtin("sympy", "identity", p7), limit=1)
    assert st["events"][-1]["type"] == "input_invalid"


def test_numeric_probe_counterexample_convexity_and_kkt(tmp_path: Path) -> None:
    session = _make_general_session(tmp_path, "num-run")

    # 1. Counterexample search finds (0.5, 0.5) violating x^2 + y^2 >= 0.6 under x + y >= 1
    p1 = _write_json(tmp_path / "cex.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {
            "variables": {"x": [-2.0, 2.0], "y": [-2.0, 2.0]},
            "constraints": [{"lhs": "x + y", "op": ">=", "rhs": "1"}],
            "claim": {"lhs": "x^2 + y^2", "op": ">=", "rhs": "0.6"},
            "samples": 300,
            "seed": 7,
        },
    })
    st = session.run(Probe.from_builtin("numeric", "counterexample_search", p1), limit=1)
    assert st["events"][-1]["classification"] == "negative_finding"
    assert st["events"][-1]["detail"] == "COUNTEREXAMPLE_WITNESS_FOUND"
    witness = st["history"][-1]["artifact"]["report"]["details"]["witness"]
    assert witness["x"] + witness["y"] >= 1.0 - 1e-7
    assert witness["x"] ** 2 + witness["y"] ** 2 < 0.6

    # 2. AM-GM holds within search budget -> NO_COUNTEREXAMPLE_IN_BUDGET (still proof_verdict=None)
    p2 = _write_json(tmp_path / "amgm.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {
            "variables": {"x": [0.01, 10.0], "y": [0.01, 10.0]},
            "claim": {"lhs": "x + y", "op": ">=", "rhs": "2 * sqrt(x * y)"},
            "samples": 200,
            "seed": 3,
        },
    })
    st = session.run(Probe.from_builtin("numeric", "counterexample_search", p2), limit=1)
    assert st["events"][-1]["classification"] == "check_completed"
    assert st["events"][-1]["detail"] == "NO_COUNTEREXAMPLE_IN_BUDGET"
    assert st["proof_verdict"] is None

    # 3. Strong convexity: x^2 + 2*y^2 is 2-strongly convex, NOT 5-strongly convex
    p3 = _write_json(tmp_path / "conv_ok.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {"variables": {"x": [-3, 3], "y": [-3, 3]}, "expr": "x^2 + 2*y^2", "mu": 2.0, "samples": 150},
    })
    st = session.run(Probe.from_builtin("numeric", "convexity_check", p3), limit=1)
    assert st["events"][-1]["detail"] == "NO_COUNTEREXAMPLE_IN_BUDGET"

    p4 = _write_json(tmp_path / "conv_bad.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {"variables": {"x": [-3, 3], "y": [-3, 3]}, "expr": "x^2 + 2*y^2", "mu": 5.0, "samples": 150},
    })
    st = session.run(Probe.from_builtin("numeric", "convexity_check", p4), limit=1)
    assert st["events"][-1]["detail"] == "COUNTEREXAMPLE_WITNESS_FOUND"

    # 4. KKT check: min x^2 + 2*y^2 s.t. 1 - x - y <= 0 -> optimum x=2/3, y=1/3, lambda=4/3
    p5 = _write_json(tmp_path / "kkt_ok.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {
            "objective": "x^2 + 2*y^2",
            "variables": ["x", "y"],
            "point": {"x": 2.0 / 3.0, "y": 1.0 / 3.0},
            "ineq_constraints": [{"expr": "1 - x - y", "multiplier": 4.0 / 3.0}],
        },
    })
    st = session.run(Probe.from_builtin("numeric", "kkt_check", p5), limit=1)
    assert st["events"][-1]["detail"] == "NUMERIC_KKT_CONSISTENT"

    p6 = _write_json(tmp_path / "kkt_bad.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {
            "objective": "x^2 + 2*y^2",
            "variables": ["x", "y"],
            "point": {"x": 2.0 / 3.0, "y": 1.0 / 3.0},
            "ineq_constraints": [{"expr": "1 - x - y", "multiplier": 0.0}],
        },
    })
    st = session.run(Probe.from_builtin("numeric", "kkt_check", p6), limit=1)
    assert st["events"][-1]["detail"] == "NUMERIC_KKT_VIOLATED"


def test_lean4_probe_sorry_axioms_and_mock_compiler(tmp_path: Path) -> None:
    # Helper checks: comments containing 'sorry' must not false-positive
    src_comment_only = "-- sorry is only in a comment\n/- nested /- sorry -/ block -/\ntheorem ok : True := trivial\n"
    assert find_forbidden_tactics(src_comment_only) == []
    assert "sorry" not in strip_lean_comments(src_comment_only)
    assert find_forbidden_tactics("theorem bad : False := by sorry\n") == ["sorry"]
    assert parse_axioms("'ok' depends on axioms: [propext, Classical.choice, Quot.sound]") == [
        "propext", "Classical.choice", "Quot.sound"
    ]
    assert parse_axioms("'ok' does not depend on any axioms") == []

    session = _make_general_session(tmp_path, "lean-run")

    # 1. Static sorry detection (works even without Lean installed)
    p_sorry = _write_json(tmp_path / "lean_sorry.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {"code": "theorem t : 1 = 1 := by sorry\n", "target_decl": "t"},
    })
    st = session.run(Probe.from_builtin("lean4", "typecheck", p_sorry), limit=1)
    assert st["events"][-1]["classification"] == "negative_finding"
    assert st["events"][-1]["detail"] == "LEAN_SORRY_DETECTED"

    # 2. Mock Lean compiler PASS with allowed standard axioms -> LEAN_TYPECHECK_PASSED, proof_verdict=None
    mock_ok = _make_mock_lean(
        tmp_path, "mock_lean_ok",
        "'my_thm' depends on axioms: [propext, Classical.choice, Quot.sound]\n",
        returncode=0,
    )
    p_ok = _write_json(tmp_path / "lean_ok.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {"code": src_comment_only, "target_decl": "my_thm", "lean_bin": str(mock_ok)},
    })
    st = session.run(Probe.from_builtin("lean4", "typecheck", p_ok), limit=1)
    assert st["events"][-1]["classification"] == "check_completed"
    assert st["events"][-1]["detail"] == "LEAN_TYPECHECK_PASSED"
    assert st["proof_verdict"] is None
    assert st["history"][-1]["artifact"]["report"]["semantic_review"] == "PENDING"

    # 3. Mock Lean compiler with custom disallowed axiom -> LEAN_DISALLOWED_AXIOM
    mock_ax = _make_mock_lean(
        tmp_path, "mock_lean_ax",
        "'my_thm' depends on axioms: [propext, my_fake_axiom]\n",
        returncode=0,
    )
    p_ax = _write_json(tmp_path / "lean_ax.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {"code": src_comment_only, "target_decl": "my_thm", "lean_bin": str(mock_ax)},
    })
    st = session.run(Probe.from_builtin("lean4", "typecheck", p_ax), limit=1)
    assert st["events"][-1]["classification"] == "negative_finding"
    assert st["events"][-1]["detail"] == "LEAN_DISALLOWED_AXIOM"
    assert st["history"][-1]["artifact"]["report"]["details"]["disallowed_axioms"] == ["my_fake_axiom"]

    # 4. Mock Lean compiler failure -> LEAN_TYPECHECK_FAILED
    mock_fail = _make_mock_lean(tmp_path, "mock_lean_fail", "error: type mismatch\n", returncode=1)
    p_fail = _write_json(tmp_path / "lean_fail.json", {
        "context": "Opt@1", "goal": "T@1",
        "params": {"code": src_comment_only, "target_decl": "my_thm", "lean_bin": str(mock_fail)},
    })
    st = session.run(Probe.from_builtin("lean4", "typecheck", p_fail), limit=1)
    assert st["events"][-1]["classification"] == "negative_finding"
    assert st["events"][-1]["detail"] == "LEAN_TYPECHECK_FAILED"


def test_cli_probes_discovery_and_general_context_start(tmp_path: Path) -> None:
    # Registry check
    names = {p["name"] for p in list_probes()}
    assert names == {"lean4", "numeric", "sympy"}

    # CLI `probes` subcommand
    p_list = subprocess.run(
        [sys.executable, "-B", str(DRIVER), "--root", str(tmp_path), "--run", "_", "probes"],
        capture_output=True, text=True, check=False,
    )
    assert p_list.returncode == 0, p_list.stderr
    listed = json.loads(p_list.stdout)
    assert listed["protocol_version"] == 1
    assert {item["name"] for item in listed["probes"]} == {"lean4", "numeric", "sympy"}

    # CLI `start` with explicit general context (does NOT use Scalar@1 oscillation grammar)
    p_start = subprocess.run(
        [
            sys.executable, "-B", str(DRIVER), "--root", str(tmp_path), "--run", "gen1",
            "start",
            "--question", "Verify KKT condition for quadratic program.",
            "--context-id", "Convex@1",
            "--context-name", "convex optimization",
            "--assumption", "x, y in R",
            "--assumption", "x + y >= 1",
        ],
        capture_output=True, text=True, check=False,
    )
    assert p_start.returncode == 0, p_start.stderr
    started = json.loads(p_start.stdout)
    assert started["context"] == "Convex@1"

    # CLI `probe numeric counterexample_search ...` directly via built-in name
    spec = _write_json(tmp_path / "cli_cex.json", {
        "context": "Convex@1", "goal": "T@1",
        "params": {
            "variables": {"x": [0.0, 2.0], "y": [0.0, 2.0]},
            "constraints": [{"lhs": "x + y", "op": ">=", "rhs": "1"}],
            "claim": {"lhs": "x^2 + y^2", "op": ">=", "rhs": "0.6"},
            "samples": 200,
        },
    })
    p_probe = subprocess.run(
        [
            sys.executable, "-B", str(DRIVER), "--root", str(tmp_path), "--run", "gen1",
            "probe", "numeric", "counterexample_search", str(spec), "--timeout", "30",
        ],
        capture_output=True, text=True, check=False,
    )
    assert p_probe.returncode == 0, p_probe.stderr
    res = json.loads(p_probe.stdout)
    assert res["steps"] == 1
    assert res["proof_verdict"] is None
    assert res["events"][0]["detail"] == "COUNTEREXAMPLE_WITNESS_FOUND"
