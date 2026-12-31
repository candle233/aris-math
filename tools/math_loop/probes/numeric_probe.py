#!/usr/bin/env python3
"""Deterministic numerical counterexample, convexity, and KKT probe (Protocol v1).

Uses the strict AST math evaluator in `protocol.py` (never Python `eval`).
Pure Python stdlib by default; uses `scipy.optimize.minimize` (Nelder-Mead) for
local violation refinement when SciPy is installed, with a deterministic
coordinate-search fallback otherwise.

Actions:
  - counterexample_search: search box/constrained domain for a claim violation
  - convexity_check:       test midpoint/chord (and optional mu-strong) convexity
  - kkt_check:             verify primal/dual feasibility, complementarity, stationarity
"""
from __future__ import annotations

import itertools
import math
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
    eval_safe_ast,
    file_sha256,
    load_probe_input,
    parse_safe_expr,
)


def _parse_var_bounds(raw_vars: Any) -> list[tuple[str, float, float, bool, bool]]:
    if not isinstance(raw_vars, dict) or not raw_vars:
        raise ValueError("'variables' must be a non-empty object mapping names to [lo, hi] or {min, max}")
    specs: list[tuple[str, float, float, bool, bool]] = []
    for name, cfg in raw_vars.items():
        if not isinstance(name, str) or not name.isidentifier() or name.startswith("_"):
            raise ValueError(f"invalid variable name: {name!r}")
        if isinstance(cfg, (list, tuple)) and len(cfg) == 2:
            lo, hi = float(cfg[0]), float(cfg[1])
            log_scale, is_int = False, False
        elif isinstance(cfg, dict):
            lo, hi = float(cfg["min"]), float(cfg["max"])
            log_scale = bool(cfg.get("log_scale", False))
            is_int = bool(cfg.get("integer", False))
        else:
            raise ValueError(f"invalid bounds for variable '{name}'")
        if not (math.isfinite(lo) and math.isfinite(hi)) or lo > hi:
            raise ValueError(f"invalid range [{lo}, {hi}] for variable '{name}'")
        specs.append((name, lo, hi, log_scale, is_int))
    return specs


def _violation_for_op(op: str, lhs: float, rhs: float, tol: float) -> tuple[float, bool]:
    """Return (violation_magnitude, is_violated) for a relational claim."""
    if op == "<=":
        viol = lhs - rhs
        return viol, viol > tol
    if op == "<":
        viol = lhs - rhs
        return viol, viol >= -tol
    if op == ">=":
        viol = rhs - lhs
        return viol, viol > tol
    if op == ">":
        viol = rhs - lhs
        return viol, viol >= -tol
    if op == "==":
        viol = abs(lhs - rhs)
        return viol, viol > tol
    raise ValueError(f"unsupported relation operator: {op!r}")


def _sample_coord(rng: random.Random, lo: float, hi: float, log_scale: bool, is_int: bool) -> float:
    if is_int:
        return float(rng.randint(math.ceil(lo), math.floor(hi)))
    if lo == hi:
        return lo
    if log_scale and lo > 0 and hi > lo:
        return math.exp(rng.uniform(math.log(lo), math.log(hi)))
    if lo >= 0 and hi > 0 and rng.random() < 0.2:
        # Probe near-zero / multiscale asymptotics even without explicit log_scale
        eps = max(lo, 1e-8)
        if eps < hi:
            return math.exp(rng.uniform(math.log(eps), math.log(hi)))
    return rng.uniform(lo, hi)


def _clamp_point(vals: list[float], specs: list[tuple[str, float, float, bool, bool]]) -> dict[str, float]:
    out: dict[str, float] = {}
    for val, (name, lo, hi, _, is_int) in zip(vals, specs):
        clamped = min(hi, max(lo, float(val)))
        if is_int:
            clamped = float(min(math.floor(hi), max(math.ceil(lo), round(clamped))))
        out[name] = clamped
    return out


def _run_counterexample_search(params: dict[str, Any]) -> tuple[str, int, dict[str, Any]]:
    specs = _parse_var_bounds(params.get("variables"))
    claim = params.get("claim")
    if not isinstance(claim, dict):
        raise ValueError("missing 'claim' object with lhs, op, rhs")
    op = str(claim.get("op", "<=")).strip()
    lhs_ast = parse_safe_expr(str(claim["lhs"]))
    rhs_ast = parse_safe_expr(str(claim["rhs"]))

    raw_constraints = params.get("constraints") or []
    if not isinstance(raw_constraints, list):
        raise ValueError("'constraints' must be a list")
    constraints: list[tuple[Any, str, Any]] = []
    for c in raw_constraints:
        if not isinstance(c, dict):
            raise ValueError("each constraint must be an object with lhs, op, rhs")
        constraints.append((parse_safe_expr(str(c["lhs"])), str(c.get("op", "<=")).strip(), parse_safe_expr(str(c["rhs"]))))

    samples = int(params.get("samples", 500))
    if samples < 1 or samples > 20000:
        raise ValueError("'samples' must be between 1 and 20000")
    seed = int(params.get("seed", 0))
    tol = float(params.get("tol", 1e-9))
    refine = bool(params.get("refine", True))

    def _is_feasible(pt: dict[str, float]) -> bool:
        for c_lhs, c_op, c_rhs in constraints:
            try:
                lv = eval_safe_ast(c_lhs, pt)
                rv = eval_safe_ast(c_rhs, pt)
            except (ValueError, ZeroDivisionError, OverflowError):
                return False
            if not (math.isfinite(lv) and math.isfinite(rv)):
                return False
            _, violated = _violation_for_op(c_op, lv, rv, tol)
            if violated:
                return False
        return True

    def _evaluate(pt: dict[str, float]) -> tuple[float, float, float, bool] | None:
        if not _is_feasible(pt):
            return None
        try:
            lv = eval_safe_ast(lhs_ast, pt)
            rv = eval_safe_ast(rhs_ast, pt)
        except (ValueError, ZeroDivisionError, OverflowError):
            return None
        if not (math.isfinite(lv) and math.isfinite(rv)):
            return None
        viol, violated = _violation_for_op(op, lv, rv, tol)
        return lv, rv, viol, violated

    candidates: list[dict[str, float]] = []
    # 1. Explicit caller-supplied test points
    for raw_pt in params.get("points") or []:
        if isinstance(raw_pt, dict):
            candidates.append({name: float(raw_pt[name]) for name, *_ in specs if name in raw_pt})

    # 2. Corners and midpoint (when dimensionality <= 6)
    midpoint = {name: (float(round((lo + hi) / 2)) if is_int else 0.5 * (lo + hi)) for name, lo, hi, _, is_int in specs}
    candidates.append(midpoint)
    if len(specs) <= 6:
        corners = itertools.product(*([lo, hi] if lo < hi else [lo] for _, lo, hi, _, _ in specs))
        for combo in itertools.islice(corners, 64):
            candidates.append({spec[0]: float(v) for spec, v in zip(specs, combo)})

    # 3. Deterministic random sampling
    rng = random.Random(seed)
    for _ in range(samples):
        candidates.append({
            name: _sample_coord(rng, lo, hi, log_scale, is_int)
            for name, lo, hi, log_scale, is_int in specs
        })

    evaluated = 0
    feasible_checked = 0
    best_record: tuple[float, dict[str, float], float, float] | None = None
    top_seeds: list[tuple[float, dict[str, float]]] = []

    for pt in candidates:
        if len(pt) != len(specs):
            continue
        evaluated += 1
        res = _evaluate(pt)
        if res is None:
            continue
        feasible_checked += 1
        lv, rv, viol, violated = res
        if violated:
            return (
                "COUNTEREXAMPLE_WITNESS_FOUND",
                1,
                {
                    "claim": claim,
                    "witness": pt,
                    "lhs_value": lv,
                    "rhs_value": rv,
                    "violation": viol,
                    "tolerance": tol,
                    "samples_evaluated": evaluated,
                    "feasible_checked": feasible_checked,
                },
            )
        if best_record is None or viol > best_record[0]:
            best_record = (viol, pt, lv, rv)
        if len(top_seeds) < 3 or viol > top_seeds[-1][0]:
            top_seeds.append((viol, pt))
            top_seeds.sort(key=lambda item: -item[0])
            top_seeds = top_seeds[:3]

    # 4. Local refinement around top feasible points (SciPy Nelder-Mead if present, else coordinate search)
    if refine and top_seeds and not any(spec[4] for spec in specs):
        try:
            from scipy.optimize import minimize as _scipy_minimize
        except ImportError:
            _scipy_minimize = None

        for _, seed_pt in top_seeds:
            x0 = [seed_pt[spec[0]] for spec in specs]
            if _scipy_minimize is not None:
                def _neg_viol(vec: Any) -> float:
                    pt = _clamp_point(list(vec), specs)
                    r = _evaluate(pt)
                    return 1e12 if r is None else -r[2]

                opt = _scipy_minimize(_neg_viol, x0, method="Nelder-Mead", options={"maxiter": 120})
                pt = _clamp_point(list(opt.x), specs)
                evaluated += 1
                res = _evaluate(pt)
                if res is not None:
                    feasible_checked += 1
                    lv, rv, viol, violated = res
                    if violated:
                        return (
                            "COUNTEREXAMPLE_WITNESS_FOUND",
                            1,
                            {
                                "claim": claim,
                                "witness": pt,
                                "lhs_value": lv,
                                "rhs_value": rv,
                                "violation": viol,
                                "tolerance": tol,
                                "refined_by": "scipy-nelder-mead",
                                "samples_evaluated": evaluated,
                                "feasible_checked": feasible_checked,
                            },
                        )
                    if best_record is None or viol > best_record[0]:
                        best_record = (viol, pt, lv, rv)
            else:
                cur = list(x0)
                cur_viol = best_record[0] if best_record else -math.inf
                step = 0.1
                for _ in range(12):
                    improved = False
                    for idx, (_, lo, hi, _, _) in enumerate(specs):
                        span = max(hi - lo, 1e-6)
                        for direction in (-1.0, 1.0):
                            trial = list(cur)
                            trial[idx] = min(hi, max(lo, cur[idx] + direction * step * span))
                            pt = _clamp_point(trial, specs)
                            evaluated += 1
                            res = _evaluate(pt)
                            if res is None:
                                continue
                            feasible_checked += 1
                            lv, rv, viol, violated = res
                            if violated:
                                return (
                                    "COUNTEREXAMPLE_WITNESS_FOUND",
                                    1,
                                    {
                                        "claim": claim,
                                        "witness": pt,
                                        "lhs_value": lv,
                                        "rhs_value": rv,
                                        "violation": viol,
                                        "tolerance": tol,
                                        "refined_by": "coordinate-search",
                                        "samples_evaluated": evaluated,
                                        "feasible_checked": feasible_checked,
                                    },
                                )
                            if viol > cur_viol:
                                cur, cur_viol = trial, viol
                                improved = True
                                if best_record is None or viol > best_record[0]:
                                    best_record = (viol, pt, lv, rv)
                    if not improved:
                        step *= 0.4

    if feasible_checked == 0:
        raise ValueError("no feasible points found inside variable bounds and constraints")

    return (
        "NO_COUNTEREXAMPLE_IN_BUDGET",
        0,
        {
            "claim": claim,
            "samples_evaluated": evaluated,
            "feasible_checked": feasible_checked,
            "max_violation": best_record[0] if best_record else None,
            "closest_point": best_record[1] if best_record else None,
            "closest_lhs": best_record[2] if best_record else None,
            "closest_rhs": best_record[3] if best_record else None,
            "tolerance": tol,
            "note": "Bounded numerical search found no counterexample; this is NOT a proof.",
        },
    )


def _run_convexity_check(params: dict[str, Any]) -> tuple[str, int, dict[str, Any]]:
    specs = _parse_var_bounds(params.get("variables"))
    expr_ast = parse_safe_expr(str(params["expr"]))
    mu = float(params.get("mu", 0.0))
    if mu < 0.0 or not math.isfinite(mu):
        raise ValueError("'mu' must be a finite nonnegative number")
    samples = int(params.get("samples", 400))
    if samples < 1 or samples > 20000:
        raise ValueError("'samples' must be between 1 and 20000")
    seed = int(params.get("seed", 0))
    tol = float(params.get("tol", 1e-7))

    rng = random.Random(seed)
    pairs_checked = 0
    max_violation = -math.inf
    worst_pair: dict[str, Any] | None = None

    def _pt() -> dict[str, float]:
        return {name: _sample_coord(rng, lo, hi, log_scale, is_int) for name, lo, hi, log_scale, is_int in specs}

    for i in range(samples):
        x = _pt()
        y = _pt()
        t = (0.5, 0.25, 0.75)[i % 3] if i % 2 == 0 else rng.uniform(0.05, 0.95)
        z = {name: t * x[name] + (1.0 - t) * y[name] for name, *_ in specs}
        try:
            fx = eval_safe_ast(expr_ast, x)
            fy = eval_safe_ast(expr_ast, y)
            fz = eval_safe_ast(expr_ast, z)
        except (ValueError, ZeroDivisionError, OverflowError):
            continue
        if not (math.isfinite(fx) and math.isfinite(fy) and math.isfinite(fz)):
            continue
        pairs_checked += 1
        sq_dist = sum((x[name] - y[name]) ** 2 for name, *_ in specs)
        rhs = t * fx + (1.0 - t) * fy - 0.5 * mu * t * (1.0 - t) * sq_dist
        viol = fz - rhs
        if viol > tol:
            return (
                "COUNTEREXAMPLE_WITNESS_FOUND",
                1,
                {
                    "expr": str(params["expr"]),
                    "mu": mu,
                    "witness": {"x": x, "y": y, "t": t, "z": z},
                    "f_z": fz,
                    "convex_rhs": rhs,
                    "violation": viol,
                    "pairs_checked": pairs_checked,
                },
            )
        if viol > max_violation:
            max_violation = viol
            worst_pair = {"x": x, "y": y, "t": t, "violation": viol}

    if pairs_checked == 0:
        raise ValueError("unable to evaluate expression at any sampled pairs")

    return (
        "NO_COUNTEREXAMPLE_IN_BUDGET",
        0,
        {
            "expr": str(params["expr"]),
            "mu": mu,
            "pairs_checked": pairs_checked,
            "max_violation": max_violation,
            "worst_pair": worst_pair,
            "note": "Bounded chord convexity check found no counterexample; this is NOT a proof.",
        },
    )


def _finite_diff_grad(expr_ast: Any, var_names: list[str], pt: dict[str, float], h: float) -> dict[str, float]:
    grad: dict[str, float] = {}
    for name in var_names:
        p_plus = dict(pt)
        p_minus = dict(pt)
        p_plus[name] = pt[name] + h
        p_minus[name] = pt[name] - h
        f_plus = eval_safe_ast(expr_ast, p_plus)
        f_minus = eval_safe_ast(expr_ast, p_minus)
        if not (math.isfinite(f_plus) and math.isfinite(f_minus)):
            raise ValueError(f"non-finite derivative estimate along '{name}'")
        grad[name] = (f_plus - f_minus) / (2.0 * h)
    return grad


def _run_kkt_check(params: dict[str, Any]) -> tuple[str, int, dict[str, Any]]:
    obj_ast = parse_safe_expr(str(params["objective"]))
    point_raw = params.get("point")
    if not isinstance(point_raw, dict) or not point_raw:
        raise ValueError("missing 'point' object mapping variable names to float values")
    var_names = list(params.get("variables") or point_raw.keys())
    pt = {name: float(point_raw[name]) for name in var_names}
    tol = float(params.get("tol", 1e-5))
    h = float(params.get("fd_step", 1e-6))

    ineq_list = params.get("ineq_constraints") or []
    eq_list = params.get("eq_constraints") or []

    lag_grad = _finite_diff_grad(obj_ast, var_names, pt, h)
    primal_violations: list[dict[str, Any]] = []
    dual_violations: list[dict[str, Any]] = []
    comp_violations: list[dict[str, Any]] = []

    for idx, item in enumerate(ineq_list):
        g_ast = parse_safe_expr(str(item["expr"]))
        lam = float(item.get("multiplier", 0.0))
        g_val = eval_safe_ast(g_ast, pt)
        if g_val > tol:
            primal_violations.append({"index": idx, "expr": item["expr"], "value": g_val})
        if lam < -tol:
            dual_violations.append({"index": idx, "expr": item["expr"], "multiplier": lam})
        if abs(lam * g_val) > tol:
            comp_violations.append({"index": idx, "expr": item["expr"], "product": lam * g_val})
        g_grad = _finite_diff_grad(g_ast, var_names, pt, h)
        for name in var_names:
            lag_grad[name] += lam * g_grad[name]

    for idx, item in enumerate(eq_list):
        h_ast = parse_safe_expr(str(item["expr"]))
        nu = float(item.get("multiplier", 0.0))
        h_val = eval_safe_ast(h_ast, pt)
        if abs(h_val) > tol:
            primal_violations.append({"index": idx, "expr": item["expr"], "value": h_val, "type": "equality"})
        h_grad = _finite_diff_grad(h_ast, var_names, pt, h)
        for name in var_names:
            lag_grad[name] += nu * h_grad[name]

    stationarity_inf_norm = max((abs(v) for v in lag_grad.values()), default=0.0)
    failed = bool(primal_violations or dual_violations or comp_violations or stationarity_inf_norm > tol)
    details = {
        "point": pt,
        "lagrangian_gradient": lag_grad,
        "stationarity_inf_norm": stationarity_inf_norm,
        "primal_violations": primal_violations,
        "dual_violations": dual_violations,
        "complementarity_violations": comp_violations,
        "tolerance": tol,
    }
    if failed:
        return "NUMERIC_KKT_VIOLATED", 1, details
    return "NUMERIC_KKT_CONSISTENT", 0, details


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        return emit_input_error("usage: numeric_probe.py <counterexample_search|convexity_check|kkt_check> <input.json>")
    action, data_path = args
    if action not in ("counterexample_search", "convexity_check", "kkt_check"):
        return emit_input_error(f"unknown numeric probe action: {action}")
    try:
        data, input_hash = load_probe_input(data_path)
        params = data.get("params") if isinstance(data.get("params"), dict) else data
        if action == "counterexample_search":
            status, rc, details = _run_counterexample_search(params)
        elif action == "convexity_check":
            status, rc, details = _run_convexity_check(params)
        else:
            status, rc, details = _run_kkt_check(params)
    except (OSError, KeyError, ValueError, TypeError, ZeroDivisionError, OverflowError) as exc:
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
        probe="numeric",
    )


if __name__ == "__main__":
    raise SystemExit(main())
