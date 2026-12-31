"""Shared protocol utilities and safe AST math evaluator for `math_loop` probes.

Pure Python standard library only. Every probe (built-in or user-supplied) obeys:
  - Exit 0: check completed positively (still `semantic_review="PENDING"`, `proof_verdict=None`)
  - Exit 1: negative scientific finding / counterexample / mismatch (`proof_verdict=None`)
  - Exit 2: typed `INPUT_ERROR` (bad specification or missing optional dependency)
  - Never executes arbitrary Python `eval`/`exec` on untrusted model text.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any

PROTOCOL_VERSION = 1

_SAFE_FUNCS: dict[str, Any] = {
    "abs": abs,
    "fabs": math.fabs,
    "min": min,
    "max": max,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "sinh": math.sinh,
    "cosh": math.cosh,
    "tanh": math.tanh,
    "exp": math.exp,
    "log": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "sqrt": math.sqrt,
    "floor": math.floor,
    "ceil": math.ceil,
    "erf": math.erf,
    "gamma": math.gamma,
    "lgamma": math.lgamma,
}

_SAFE_CONSTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
    "inf": math.inf,
}


def canonical_encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def canonical_digest(value: Any) -> str:
    return hashlib.sha256(canonical_encode(value).encode("utf-8")).hexdigest()


def file_sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).resolve().read_bytes()).hexdigest()


def load_probe_input(path: str | Path) -> tuple[dict[str, Any], str]:
    raw = Path(path).read_bytes()
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("probe input must be a JSON object")
    for req in ("context", "goal"):
        if not isinstance(data.get(req), str) or not data[req].strip():
            raise ValueError(f"missing required versioned '{req}' field")
    return data, canonical_digest(data)


def emit_input_error(reason: str) -> int:
    payload = {
        "protocol_version": PROTOCOL_VERSION,
        "status": "INPUT_ERROR",
        "reason": str(reason).strip() or "invalid probe input",
        "proof_verdict": None,
    }
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 2


def emit_result(
    status: str,
    *,
    action: str,
    goal: str,
    context: str,
    input_sha256: str,
    script_sha256: str,
    details: dict[str, Any],
    returncode: int,
    probe: str | None = None,
) -> int:
    if returncode not in (0, 1):
        raise ValueError("emit_result returncode must be 0 or 1")
    if not isinstance(details, dict) or not details:
        raise ValueError("details must be a non-empty JSON object")
    payload: dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION,
        "status": status,
        "action": action,
        "goal": goal,
        "context": context,
        "input_sha256": input_sha256,
        "script_sha256": script_sha256,
        "semantic_review": "PENDING",
        "proof_verdict": None,
        "details": details,
    }
    if probe:
        payload["probe"] = probe
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return returncode


def parse_safe_expr(expr_str: str) -> ast.Expression:
    """Parse a mathematical expression using a strict AST whitelist (no Python eval)."""
    if not isinstance(expr_str, str) or not expr_str.strip():
        raise ValueError("expression must be a non-empty string")
    normalized = expr_str.strip().replace("^", "**")
    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"invalid math expression '{expr_str}': {exc.msg}") from exc
    _validate_ast(tree.body)
    return tree


def _validate_ast(node: ast.AST) -> None:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError(f"unsupported constant type: {type(node.value).__name__}")
        return
    if isinstance(node, ast.Name):
        if node.id.startswith("_"):
            raise ValueError(f"disallowed identifier: {node.id}")
        return
    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.UAdd, ast.USub)):
            raise ValueError(f"unsupported unary operator: {type(node.op).__name__}")
        _validate_ast(node.operand)
        return
    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            raise ValueError(f"unsupported binary operator: {type(node.op).__name__}")
        _validate_ast(node.left)
        _validate_ast(node.right)
        return
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCS:
            name = node.func.id if isinstance(node.func, ast.Name) else type(node.func).__name__
            raise ValueError(f"unsupported function call: {name}")
        if node.keywords:
            raise ValueError("keyword arguments are not allowed in math expressions")
        for arg in node.args:
            _validate_ast(arg)
        return
    raise ValueError(f"disallowed expression syntax: {type(node).__name__}")


def eval_safe_ast(node: ast.AST, env: dict[str, float]) -> float:
    if isinstance(node, ast.Expression):
        return eval_safe_ast(node.body, env)
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id in env:
            return float(env[node.id])
        if node.id in _SAFE_CONSTS:
            return _SAFE_CONSTS[node.id]
        raise ValueError(f"unknown symbol: {node.id}")
    if isinstance(node, ast.UnaryOp):
        val = eval_safe_ast(node.operand, env)
        return val if isinstance(node.op, ast.UAdd) else -val
    if isinstance(node, ast.BinOp):
        left = eval_safe_ast(node.left, env)
        right = eval_safe_ast(node.right, env)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.Pow):
            if abs(right) > 1000:
                raise OverflowError("exponent exceeds safety bound")
            res = left ** right
            if isinstance(res, complex):
                raise ValueError("complex result in real expression")
            return float(res)
    if isinstance(node, ast.Call):
        fn = _SAFE_FUNCS[node.func.id]  # type: ignore[union-attr]
        args = [eval_safe_ast(arg, env) for arg in node.args]
        res = fn(*args)
        if isinstance(res, complex):
            raise ValueError("complex result in real expression")
        return float(res)
    raise ValueError(f"unsupported AST node: {type(node).__name__}")


def safe_eval_expr(expr_str: str, env: dict[str, float]) -> float:
    return eval_safe_ast(parse_safe_expr(expr_str), env)
