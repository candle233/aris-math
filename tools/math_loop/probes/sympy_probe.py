#!/usr/bin/env python3
"""SymPy symbolic verification probe for `math_loop` (Protocol v1).

Actions:
  - identity:   check `lhs == rhs` symbolically; attempt numeric disproof on failure
  - derivative: compute/verify symbolic (partial/higher-order) derivatives
  - limit:      compute/verify symbolic limits (finite or +/-oo, directional)
  - series:     compute/verify truncated Taylor/asymptotic series expansion

Never uses raw Python `eval`. Always returns `proof_verdict: null`.
"""
from __future__ import annotations

import ast
import math
import os
from pathlib import Path
import random
import sys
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

ALLOWED_SYMPY_FUNCS = (
    "sin", "cos", "tan", "asin", "acos", "atan",
    "sinh", "cosh", "tanh", "asinh", "acosh", "atanh",
    "exp", "log", "sqrt", "Abs", "sign", "floor", "ceiling",
    "Max", "Min", "Rational", "factorial", "gamma", "erf",
)

ALLOWED_SYMPY_CONSTS = ("pi", "E", "I", "oo", "zoo", "S")


def _validate_sympy_ast(expr_str: str) -> str:
    if not isinstance(expr_str, str) or not expr_str.strip():
        raise ValueError("expression must be a non-empty string")
    normalized = expr_str.strip().replace("^", "**")
    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"invalid expression '{expr_str}': {exc.msg}") from exc

    allowed_calls = set(ALLOWED_SYMPY_FUNCS) | {"abs", "ln"}

    def _walk(node: ast.AST) -> None:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise ValueError(f"disallowed constant: {type(node.value).__name__}")
            return
        if isinstance(node, ast.Name):
            if node.id.startswith("_"):
                raise ValueError(f"disallowed symbol name: {node.id}")
            return
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            _walk(node.operand)
            return
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            _walk(node.left)
            _walk(node.right)
            return
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id not in allowed_calls:
                raise ValueError(f"disallowed function call: {node.func.id}")
            if node.keywords:
                raise ValueError("keyword arguments are not allowed")
            for arg in node.args:
                _walk(arg)
            return
        raise ValueError(f"disallowed syntax in expression: {type(node).__name__}")

    _walk(tree.body)
    return normalized


def _build_env(sp: Any, symbols_spec: dict[str, Any] | list[str] | None) -> tuple[dict[str, Any], dict[str, dict[str, bool]]]:
    allowed_assumptions = {"real", "positive", "negative", "nonnegative", "nonpositive", "integer", "nonzero", "finite"}
    sym_map: dict[str, Any] = {}
    assump_map: dict[str, dict[str, bool]] = {}
    if isinstance(symbols_spec, list):
        for name in symbols_spec:
            if not isinstance(name, str) or not name.isidentifier() or name.startswith("_"):
                raise ValueError(f"invalid symbol name: {name!r}")
            sym_map[name] = sp.Symbol(name, real=True)
            assump_map[name] = {"real": True}
    elif isinstance(symbols_spec, dict):
        for name, props in symbols_spec.items():
            if not isinstance(name, str) or not name.isidentifier() or name.startswith("_"):
                raise ValueError(f"invalid symbol name: {name!r}")
            if not isinstance(props, dict):
                raise ValueError(f"symbol assumptions for '{name}' must be an object")
            clean = {k: bool(v) for k, v in props.items() if k in allowed_assumptions}
            sym_map[name] = sp.Symbol(name, **clean)
            assump_map[name] = clean

    local_dict: dict[str, Any] = dict(sym_map)
    for fn_name in ALLOWED_SYMPY_FUNCS:
        if hasattr(sp, fn_name):
            local_dict[fn_name] = getattr(sp, fn_name)
    local_dict["abs"] = sp.Abs
    local_dict["ln"] = sp.log
    local_dict["e"] = sp.E
    for cname in ALLOWED_SYMPY_CONSTS:
        if hasattr(sp, cname):
            local_dict[cname] = getattr(sp, cname)
    return local_dict, assump_map


def _parse(sp: Any, expr_str: str, local_dict: dict[str, Any]) -> Any:
    normalized = _validate_sympy_ast(expr_str)
    from sympy.parsing.sympy_parser import parse_expr

    global_dict = {
        "__builtins__": {},
        "Symbol": sp.Symbol,
        "Integer": sp.Integer,
        "Float": sp.Float,
        "Rational": sp.Rational,
    }
    return parse_expr(normalized, local_dict=local_dict, global_dict=global_dict, evaluate=True)


def _domain_obligations(sp, params, action):
    """Inspect the original syntax before SymPy cancels poles or nested compositions.

    These are sufficient checks for common real-domain restrictions, not a
    decision procedure. Unknown conditions must be discharged separately.
    """
    local, _ = _build_env(sp, params.get("symbols"))
    conditions = set()

    def value(node):
        return _parse(sp, ast.unparse(node), local)

    def check(arg, sign):
        if getattr(arg, "is_" + sign, None) is not True:
            conditions.add(f"{arg} must be {sign}")

    for key in (("lhs", "rhs") if action == "identity" else ("expr", "expected")):
        if params.get(key) is None:
            continue
        tree = ast.parse(_validate_sympy_ast(str(params[key])), mode="eval")
        for node in ast.walk(tree):
            if isinstance(node, ast.BinOp):
                if isinstance(node.op, ast.Div):
                    check(value(node.right), "nonzero")
                if isinstance(node.op, ast.Pow):
                    base, exp = value(node.left), value(node.right)
                    if exp.is_integer is not True:
                        check(base, "positive")
                    elif exp.is_nonnegative is not True:
                        check(base, "nonzero")
            if not isinstance(node, ast.Call) or not node.args:
                continue
            fn, arg = node.func.id, value(node.args[0])
            if fn in ("ln", "log"):
                check(arg, "positive")
                if len(node.args) > 1:
                    base = value(node.args[1])
                    check(base, "positive")
                    check(base - 1, "nonzero")
            elif fn == "sqrt":
                check(arg, "positive" if action == "derivative" else "nonnegative")
            elif fn == "tan":
                check(sp.cos(arg), "nonzero")
            elif fn in ("asin", "acos", "atanh"):
                check(1-arg**2, "positive" if action == "derivative" or fn == "atanh" else "nonnegative")
            elif fn == "acosh":
                check(arg-1, "positive" if action == "derivative" else "nonnegative")
            elif action == "derivative" and fn in ("Abs", "abs", "sign"):
                check(arg, "nonzero")
    return sorted(conditions)


def _is_zero_symbolic(sp: Any, diff_expr: Any) -> tuple[bool, Any]:
    candidates = [diff_expr, sp.expand(diff_expr), sp.cancel(diff_expr), sp.simplify(diff_expr)]
    for cand in candidates:
        if cand == 0 or getattr(cand, "is_zero", False) is True:
            return True, sp.Integer(0)
    trig = sp.trigsimp(candidates[-1])
    if trig == 0 or getattr(trig, "is_zero", False) is True:
        return True, sp.Integer(0)
    return False, trig


def _numeric_disproof(sp: Any, diff_expr: Any, assump_map: dict[str, dict[str, bool]], tol: float = 1e-7) -> dict[str, Any] | None:
    free = sorted(diff_expr.free_symbols, key=lambda s: s.name)
    rng = random.Random(20260401)
    for _ in range(24):
        subs: dict[Any, Any] = {}
        point: dict[str, float | int] = {}
        for sym in free:
            props = assump_map.get(sym.name, {})
            if props.get("integer"):
                if props.get("positive"):
                    val = rng.randint(1, 12)
                elif props.get("nonnegative"):
                    val = rng.randint(0, 12)
                elif props.get("negative"):
                    val = rng.randint(-12, -1)
                else:
                    val = rng.randint(-8, 8)
                    if props.get("nonzero") and val == 0:
                        val = 3
            else:
                if props.get("positive"):
                    val = round(rng.uniform(0.15, 4.5), 4)
                elif props.get("nonnegative"):
                    val = round(rng.uniform(0.0, 4.5), 4)
                elif props.get("negative"):
                    val = round(rng.uniform(-4.5, -0.15), 4)
                else:
                    val = round(rng.uniform(-3.5, 3.5), 4)
                    if props.get("nonzero") and abs(val) < 1e-3:
                        val = 1.25
            subs[sym] = sp.nsimplify(val) if isinstance(val, int) else sp.Float(val, 20)
            point[sym.name] = val
        try:
            evaluated = complex(diff_expr.subs(subs).evalf(20))
        except Exception:
            continue
        mag = abs(evaluated)
        if math.isfinite(mag) and mag > tol:
            return {
                "point": point,
                "diff_magnitude": mag,
                "diff_real": evaluated.real,
                "diff_imag": evaluated.imag,
            }
    return None


def _run_identity(sp: Any, params: dict[str, Any]) -> tuple[str, int, dict[str, Any]]:
    local_dict, assump_map = _build_env(sp, params.get("symbols"))
    lhs = _parse(sp, params["lhs"], local_dict)
    rhs = _parse(sp, params["rhs"], local_dict)
    tol = float(params.get("tol", 1e-7))
    ok, residual = _is_zero_symbolic(sp, lhs - rhs)
    if ok:
        return (
            "SYMBOLIC_IDENTITY_HOLDS",
            0,
            {
                "lhs": str(lhs),
                "rhs": str(rhs),
                "simplified_diff": "0",
                "note": "Symbolic algebraic/trigonometric simplification reduced lhs - rhs to 0 under stated symbol assumptions.",
            },
        )
    witness = _numeric_disproof(sp, residual, assump_map, tol=tol)
    if witness is not None:
        return (
            "SYMBOLIC_COUNTEREXAMPLE_FOUND",
            1,
            {
                "lhs": str(lhs),
                "rhs": str(rhs),
                "simplified_diff": str(residual),
                "witness": witness,
            },
        )
    return (
        "SYMBOLIC_IDENTITY_FAILED",
        1,
        {
            "lhs": str(lhs),
            "rhs": str(rhs),
            "simplified_diff": str(residual),
            "note": "Symbolic simplification did not reduce lhs - rhs to 0.",
        },
    )


def _variables(sp, params):
    local, assumptions = _build_env(sp, params.get("symbols"))
    names = params.get("vars", [params.get("var")])
    if not isinstance(names, list) or any(not isinstance(v, str) or not v.isidentifier() for v in names):
        raise ValueError("expected variable names")
    for name in names:
        local.setdefault(name, sp.Symbol(name, real=True))
        if not isinstance(local[name], sp.Symbol):
            raise ValueError("variable name conflicts with a built-in constant or function")
    return local, assumptions


def _run_derivative(sp: Any, params: dict[str, Any]) -> tuple[str, int, dict[str, Any]]:
    local_dict, assump_map = _variables(sp, params)
    expr = _parse(sp, params["expr"], local_dict)
    if "vars" in params:
        var_list = params["vars"]
        if not isinstance(var_list, list) or not var_list:
            raise ValueError("'vars' must be a non-empty list of variable names")
        diff_args = [local_dict.get(v) or sp.Symbol(v, real=True) for v in var_list]
        computed = sp.diff(expr, *diff_args)
    else:
        var_name = params.get("var")
        if not isinstance(var_name, str) or not var_name.strip():
            raise ValueError("missing 'var' or 'vars' for derivative action")
        order = int(params.get("order", 1))
        if order < 1 or order > 12:
            raise ValueError("derivative order must be between 1 and 12")
        sym = local_dict.get(var_name) or sp.Symbol(var_name, real=True)
        computed = sp.diff(expr, sym, order)

    computed_simp = sp.simplify(computed)
    details: dict[str, Any] = {
        "expr": str(expr),
        "computed": str(computed_simp),
        "latex": sp.latex(computed_simp),
    }
    if "expected" not in params or params["expected"] is None:
        return "SYMBOLIC_DERIVATIVE_COMPUTED", 0, details

    expected = _parse(sp, params["expected"], local_dict)
    details["expected"] = str(expected)
    ok, residual = _is_zero_symbolic(sp, computed_simp - expected)
    if ok:
        details["simplified_diff"] = "0"
        return "SYMBOLIC_DERIVATIVE_VERIFIED", 0, details
    details["simplified_diff"] = str(residual)
    witness = _numeric_disproof(sp, residual, assump_map)
    if witness is not None:
        details["witness"] = witness
    return "SYMBOLIC_DERIVATIVE_MISMATCH", 1, details


def _run_limit(sp: Any, params: dict[str, Any]) -> tuple[str, int, dict[str, Any]]:
    local_dict, _ = _variables(sp, params)
    expr = _parse(sp, params["expr"], local_dict)
    var_name = params.get("var")
    if not isinstance(var_name, str) or not var_name.strip():
        raise ValueError("missing 'var' for limit action")
    sym = local_dict.get(var_name) or sp.Symbol(var_name, real=True)
    point = _parse(sp, str(params.get("point", "0")), local_dict)
    direction = str(params.get("dir", "+-"))
    if direction not in ("+", "-", "+-"):
        raise ValueError("limit 'dir' must be '+', '-', or '+-'")
    try:
        computed = sp.limit(expr, sym, point, dir=direction)
    except (ValueError, NotImplementedError) as exc:
        return "SYMBOLIC_LIMIT_UNRESOLVED", 0, {"expr": str(expr), "reason": str(exc), "dir": direction}
    details: dict[str, Any] = {
        "expr": str(expr),
        "var": var_name,
        "point": str(point),
        "dir": direction,
        "computed": str(computed),
        "latex": sp.latex(computed),
    }
    if computed.has(sp.AccumBounds, sp.Limit, sp.zoo, sp.nan):
        return "SYMBOLIC_LIMIT_UNRESOLVED", 0, details
    if "expected" not in params or params["expected"] is None:
        return "SYMBOLIC_LIMIT_COMPUTED", 0, details

    expected = _parse(sp, str(params["expected"]), local_dict)
    details["expected"] = str(expected)
    if computed == expected:
        return "SYMBOLIC_LIMIT_VERIFIED", 0, details
    if computed.is_finite and expected.is_finite:
        ok, residual = _is_zero_symbolic(sp, computed - expected)
        if ok:
            return "SYMBOLIC_LIMIT_VERIFIED", 0, details
        details["simplified_diff"] = str(residual)
    return "SYMBOLIC_LIMIT_MISMATCH", 1, details


def _run_series(sp: Any, params: dict[str, Any]) -> tuple[str, int, dict[str, Any]]:
    local_dict, _ = _variables(sp, params)
    expr = _parse(sp, params["expr"], local_dict)
    var_name = params.get("var")
    if not isinstance(var_name, str) or not var_name.strip():
        raise ValueError("missing 'var' for series action")
    sym = local_dict.get(var_name) or sp.Symbol(var_name, real=True)
    point = _parse(sp, str(params.get("point", "0")), local_dict)
    order = int(params.get("order", 4))
    if order < 1 or order > 12:
        raise ValueError("series order must be between 1 and 12")
    poly = sp.series(expr, sym, point, n=order).removeO()
    details: dict[str, Any] = {
        "expr": str(expr),
        "var": var_name,
        "point": str(point),
        "order": order,
        "truncated_poly": str(poly),
        "latex": sp.latex(poly),
    }
    if "expected" not in params or params["expected"] is None:
        return "SYMBOLIC_SIMPLIFIED", 0, details
    expected = _parse(sp, str(params["expected"]), local_dict)
    details["expected"] = str(expected)
    ok, residual = _is_zero_symbolic(sp, poly - expected)
    if ok:
        return "SYMBOLIC_SIMPLIFIED", 0, details
    details["simplified_diff"] = str(residual)
    return "SYMBOLIC_IDENTITY_FAILED", 1, details


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        return emit_input_error("usage: sympy_probe.py <identity|derivative|limit|series> <input.json>")
    action, data_path = args
    if action not in ("identity", "derivative", "limit", "series"):
        return emit_input_error(f"unknown sympy probe action: {action}")
    try:
        # Avoid noisy Windows DLL-mismatch faulthandler traces when optional gmpy2 is broken.
        os.environ.setdefault("MPMATH_NOGMPY", "1")
        os.environ.setdefault("SYMPY_GROUND_TYPES", "python")
        import sympy as sp
    except ImportError:
        return emit_input_error("optional dependency 'sympy' is not installed in this Python environment")

    try:
        data, input_hash = load_probe_input(data_path)
        params = data.get("params") if isinstance(data.get("params"), dict) else data
        obligations = _domain_obligations(sp, params, action) if action in ("identity", "derivative") else []
        if obligations:
            status, rc = "SYMBOLIC_DOMAIN_UNRESOLVED", 0
            details = {"conditions": obligations, "reason": "Check the domain before simplification."}
        elif action == "identity":
            status, rc, details = _run_identity(sp, params)
        elif action == "derivative":
            status, rc, details = _run_derivative(sp, params)
        elif action == "limit":
            status, rc, details = _run_limit(sp, params)
        else:
            status, rc, details = _run_series(sp, params)
    except (OSError, KeyError, ValueError, TypeError, ZeroDivisionError) as exc:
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
        probe="sympy",
    )


if __name__ == "__main__":
    raise SystemExit(main())
