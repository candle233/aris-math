"""General-purpose computation probe registry for `tools.math_loop`.

Each built-in probe is an isolated subprocess CLI speaking Probe Protocol v1
(`tools/math_loop/probes/protocol.py`):
  - `sympy`:   symbolic identity, derivative, limit, and series verification
  - `numeric`: bounded numerical counterexample search, convexity check, KKT check
  - `lean4`:   Lean 4 single-claim compilation + sorry/axiom receipt (`proof_verdict=null`)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

PROBES_DIR = Path(__file__).resolve().parent

BUILTIN_PROBES: dict[str, dict[str, Any]] = {
    "sympy": {
        "script": PROBES_DIR / "sympy_probe.py",
        "actions": ("identity", "derivative", "limit", "series"),
        "optional_deps": ("sympy",),
        "summary": "Symbolic algebra/calculus verification (identities, derivatives, limits, series) with numerical disproof.",
    },
    "numeric": {
        "script": PROBES_DIR / "numeric_probe.py",
        "actions": ("counterexample_search", "convexity_check", "kkt_check"),
        "optional_deps": ("scipy (optional refinement)",),
        "summary": "Deterministic bounded numerical counterexample search, (strong) convexity tests, and KKT residual checks.",
    },
    "lean4": {
        "script": PROBES_DIR / "lean4_probe.py",
        "actions": ("typecheck",),
        "optional_deps": ("lean or lake",),
        "summary": "Lean 4 single-claim compilation receipt with sorry detection and #print axioms audit.",
    },
}


def resolve_probe_script(name_or_path: str | Path) -> Path:
    """Resolve a built-in probe name (e.g. 'sympy' or '@sympy') or an explicit script path."""
    raw = str(name_or_path).strip()
    key = raw[1:] if raw.startswith("@") else raw
    path = Path(raw)
    if key in BUILTIN_PROBES and (raw.startswith("@") or not path.exists()):
        return BUILTIN_PROBES[key]["script"]
    return path


def list_probes() -> list[dict[str, Any]]:
    return [
        {
            "name": name,
            "script": str(meta["script"]),
            "actions": list(meta["actions"]),
            "optional_deps": list(meta["optional_deps"]),
            "summary": meta["summary"],
        }
        for name, meta in sorted(BUILTIN_PROBES.items())
    ]


__all__ = ["BUILTIN_PROBES", "PROBES_DIR", "list_probes", "resolve_probe_script"]
