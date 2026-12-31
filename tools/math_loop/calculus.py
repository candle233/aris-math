"""Offline candidate generator for scalar oscillatory least squares.

No network, model, computer algebra package, answer file or proof authority.
Each call consumes one scheduled question. A revision is parsed again and
each observation is checked against that exact target before it is used.
"""
from dataclasses import asdict
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
import runpy

from ._quadratic import Family, add, parse_family, power, product, rational, request, residual
from .journal import digest


@lru_cache(maxsize=1)
def _scale_tool():
    path = Path(__file__).resolve().parents[2] / "skills/aris-analysis/scripts/scales.py"
    return runpy.run_path(str(path))["describe"]


def _scales(a, b):
    # Existing exact tool takes n -> infinity. Its result checks the normalized
    # sine at h = 1/n. The proof on continuous h is a separate estimate.
    return _scale_tool()("oscillation", Fraction(a), Fraction(b))


def specification(question: str) -> dict:
    if not isinstance(question, str) or not question.strip():
        raise ValueError("a question is required")
    try:
        scope, family = request(question)
        parameters = {"scope": scope}
        assumptions = family.assumptions
        if scope == "abstract":
            assumptions += ["uniformly strongly convex in u", "uniform convergence of minimizers"]
        else:
            parameters["family"] = asdict(family)
    except (ValueError, ZeroDivisionError) as exc:
        # The host can still research questions outside this small grammar.
        parameters = {"scope": "unsupported", "reason": str(exc)}
        assumptions = ["Use only the hypotheses in the original question."]
    parameters["question_digest"] = digest(question)
    context = {"id": "Scalar@1", "ctx": "Scalar@1", "kind": "context",
               "name": "parameter differentiation", "logic": "classical",
               "assumptions": assumptions, "parameters": parameters}
    goal = {"id": "T@1", "ctx": context["id"], "kind": "goal",
            "name": "research question", "statement": question}
    return {"context": context["id"], "goal": goal["id"], "snapshot": [context, goal]}


def _reply(task, kind, detail, artifact, **extra):
    result = {"type": kind, "target": task["target"], "detail": detail,
              "artifact": artifact, **extra}
    statement_digest = (task["context"]["parameters"]["question_digest"]
                        if kind == "counterexample_candidate" else digest(task["statement"]))
    result["source_ref"] = "local:calculus:" + digest([task["context"], statement_digest, result])
    return result


def _gap(task, reason):
    return {"type": "no_progress", "target": task["target"], "detail": reason}


def _search(f):
    """Probe the equality boundary, respecting any fixed exponent when possible."""
    fixed = [s for s in (f.a, f.b) if rational(s)]
    probes = sorted(set(map(Fraction, fixed + ["1", "2"])))
    pairs = [(a, b) for a in probes for b in probes]
    pairs.sort(key=lambda pair: (sum(rational(v) and Fraction(v) != k
                                     for v, k in zip((f.a, f.b), pair)), abs(pair[0] - pair[1])))
    for a, b in pairs:
        report = _scales(a, b)
        if report["sup_norm"]["limit"] == "zero" and report["derivative_sup_norm"]["limit"] != "zero":
            return f.at(a, b), report
    raise ValueError("no witness found in the probe set")


def _subsequences(f):
    # At x=1 the derivative of the wave takes both signs along h -> 0.
    phases = ("2*pi*n", "2*pi*n+pi") if f.wave == "sin" else ("2*pi*n+pi/2", "2*pi*n+3*pi/2")
    reciprocal = 1 / Fraction(f.b) if rational(f.b) else f"1/{f.b}"
    return ["h=" + power(f"(1/({p}))", reciprocal) for p in phases]


def _minimizers(f):
    base = product(Fraction(f.slope), f.x)
    error = product(abs(Fraction(f.scale)), power("h", f.a))
    return (f"每个 h>0 下损失光滑，关于 {f.u} 的二阶导数恒为 1，因此强凸常数与 h、{f.x} 无关。"
            f"平方项唯一取零给出 S_h({f.x})={f.center}，极限 S({f.x})={base}。"
            f"在整个实轴上振荡因子绝对值至多为 1 且取到 1，故 sup|S_h-S|={error}→0。")


def _challenge(task, family, abstract):
    f, report = _search(family)
    plus, minus = _subsequences(f)
    slope_error = product(abs(Fraction(f.scale)), power("h", Fraction(f.a) - Fraction(f.b)))
    point = "0" if f.wave == "sin" else "1"
    in_family = all(not rational(v) or v == candidate
                    for v, candidate in ((family.a, f.a), (family.b, f.b)))
    detail = (f"考察通用蕴含。取 {f.formula}，{f.u},{f.x}∈R，0<h≤1。"
              + _minimizers(f)
              + f"链式法则给出导数误差 {derivative(f)['error']}。")
    if point == "0":
        detail += f"固定 {f.x}=0，误差绝对值 {slope_error} 不趋零。"
    detail += (f"固定 {f.x}=1，沿 {plus} 和 {minus}（整数 n→∞），"
               f"导数误差符号相反且绝对值为 {slope_error}，连逐点极限也不存在。"
               "这质疑了原蕴含，结论只需一个固定参数点失败。")
    if not in_family:
        detail += "该反例只针对通用命题，未否定给定固定幂的特例。"
    if abstract:
        # Increase the amplitude power by the measured n-growth plus one.
        # Recheck the n^-1 scale exactly without an unbounded search.
        a = Fraction(f.a) + Fraction(report["derivative_sup_norm"]["exponent"]) + 1
        if _scales(a, f.b)["derivative_sup_norm"] != {"exponent": "-1", "limit": "zero"}:
            return _gap(task, "候选修订的尺度复算未能确认 h 上界。")
        revised = f.at(a, f.b)
        aim = "证明解映射参数导数绝对值的统一上界为 h。"
    else:
        revised = family
        aim = "求解映射参数导数一致收敛的充要条件，分别检验显式求导和隐式微分。"
        if family.w:
            aim += "另检验复合导数在单个训练点的推论。"
    statement = "，".join(revised.assumptions) + "。仅对 " + revised.formula + "，" + aim
    return _reply(task, "counterexample_candidate", detail,
                  {"kind": "counterexample", "witness": report, "formula": f.formula, "in_family": in_family,
                   "point": point, "subsequence": plus, "other_subsequence": minus,
                   "scale_scope": "normalized sine at h=1/n, continuous proof in detail"},
                  revision_statement=statement, revision_scope=revised.formula,
                  domain=f"{f.u},{f.x} in R", quantifiers="fixed powers, all real parameters, h -> 0+")


def derivative(f, implicit=False):
    """Differentiate the center, or the residual with u held fixed in the FOC."""
    sign = -1 if implicit else 1
    coefficient = sign * Fraction(f.scale)
    wave = "cos" if f.wave == "sin" else "sin"
    if f.wave == "cos":
        coefficient *= -1
    if rational(f.a) and rational(f.b):
        exponent = str(Fraction(f.a) - Fraction(f.b))
    else:
        exponent = "0" if f.a == f.b else f"{f.a}-{f.b}"
    amplitude = power("h", exponent)
    term = f"{wave}({f.phase})"
    factor = term if amplitude == "1" else f"{amplitude}*{term}"
    partial = add(str(sign * Fraction(f.slope)), product(coefficient, factor))
    # For F = dJ/du, F_u = 1. Implicit differentiation gives -F_x/F_u.
    slope_error = product(sign * coefficient, factor)
    return {"derivative_sup": product(abs(coefficient), amplitude), "exponent": exponent,
            "error": slope_error, "partial": partial, "value": add(f.slope, slope_error)}


def _derivation(task, f, method):
    d = derivative(f, implicit=(method == "implicit"))
    needs = ["unit curvature and attained scalar minimum", "positive fixed powers",
             "real parameter domain", "bounded trigonometric derivative attaining unit magnitude"]
    if method == "explicit":
        detail = _minimizers(f) + f"对显式解求导，内相位导数为 1/{power('h', f.b)}，"
    else:
        detail = (f"另从 F=∂{f.loss}_h/∂{f.u}={residual(f)}=0 出发。"
                  f"F 光滑，F_{f.u}=1 可逆。F 关于 {f.u} 仿射满射，唯一根为全局最小点。"
                  f"固定 {f.u} 算得 F_{f.x}={d['partial']}。隐函数定理给出 "
                  f"S_h'=-F_{f.x}/F_{f.u}，")
    at = "0" if f.wave == "sin" else f"(pi/2)*{power('h', f.b)}"
    detail += (f"S_h'={d['value']}，S'={f.slope}。"
               f"三角因子绝对值≤1，在 {f.x}={at} 取到 1，故 sup|S_h'-S'|={d['derivative_sup']}。")
    return _reply(task, "observation", detail, {"kind": method, "needs": needs, **d})


def _pullback(task, f, observation):
    multiplier = Fraction(f.multiplier)
    at_zero = multiplier if f.degree == 1 else Fraction(0)
    jacobian = product(f.degree * multiplier, power(f.w, f.degree - 1))
    d = observation["artifact"]
    composed = d["error"].replace(f"({f.x}/", f"(({f.mapping})/")
    detail = (f"令 g({f.w})={f.mapping}，g'({f.w})={jacobian}。"
              f"复合导数误差为 g'({f.w})·(S_h'-S')(g({f.w}))=({jacobian})*({composed})。")
    if not at_zero:
        detail += (f"在 {f.w}=0 两个复合导数恒为 0，不能除以零来推断原导数收敛。")
        if f.wave == "sin":
            detail += f"例如振幅和频率幂均取 1，原导数在 {f.x}=0 的误差恒为 {f.scale}。"
        else:
            detail += f"本余弦族在 {f.x}=0 的原误差恒为零来自正弦因子，不能归功于复合检验。"
    else:
        detail += f"在 {f.w}=0 可除以 {at_zero} 恢复原点的导数误差。"
        if f.wave == "sin":
            detail += f"本族原点误差绝对值恰等于 {d['derivative_sup']}，故此时也能判定一致收敛。"
        else:
            detail += "余弦族的原点误差恒为零，因此该点不能判定一致收敛。"
    phase = "2*pi*n" if f.wave == "sin" else "2*pi*n+pi/2"
    detail += (f"固定 {f.w}≠0 时 g'({f.w})≠0，除回去可恢复对应像点的导数收敛。"
               f"本族还可取 h=(|g({f.w})|/({phase}))^(1/({f.b}))，n→∞。"
               f"此时三角因子绝对值为 1，故该点收敛也要求 {d['derivative_sup']}→0。"
               "最后一步依赖本族的振荡结构，仅凭链式法则无法推广到所有点。")
    factor = product(abs(multiplier) * f.degree, power("R", f.degree - 1))
    bound = "*".join(v for v in (factor, d["derivative_sup"]) if v != "1") or "1"
    detail += f"固定 R>0，在 |{f.w}|≤R 上复合导数误差至多为 {bound}。"
    if f.degree > 1:
        detail += "该界依赖 R，不能据此得到整个实轴上的一致估计。"
    return _reply(task, "observation", detail,
                  {"kind": "pullback", "compact_bound": bound, "jacobian": jacobian, "jacobian_at_zero": str(at_zero),
                   "detects_all_at_zero": bool(at_zero), "infers_decay_at_zero": bool(at_zero) and f.wave == "sin",
                   "uses": [observation["source_ref"]]})


def _criterion(task, f, observations):
    direct, implicit = (observations[k]["artifact"] for k in ("explicit", "implicit"))
    if any(direct[k] != implicit[k] for k in ("value", "derivative_sup", "exponent", "needs")):
        return _gap(task, "显式和隐式微分的结果不一致，需要复核。")
    exponent, bound = direct["exponent"], direct["derivative_sup"]
    numeric = rational(f.a) and rational(f.b)
    uniform = Fraction(exponent) > 0 if numeric or exponent == "0" else None
    condition = f"{f.a}>{f.b}"
    detail = (f"由两条推导分别得到 sup_{{{f.x}∈R}}|S_h'-S'|={bound}。"
              f"充要条件为 {condition}。固定两个正幂，先对实参数取上确界再令 h↓0。"
              "幂差为正时该上界趋零，幂差为零时为非零常数，幂差为负时发散。"
              "两条推导共享标量极小点的存在唯一性、固定正幂、实轴定义域和三角因子的锐界。"
              "两条推导仍需独立审查。")
    if f.wave == "sin":
        detail += f"固定 {f.x}=0，误差绝对值恰为 {bound}，故所有点逐点收敛也要求 {condition}。"
    else:
        plus, minus = _subsequences(f)
        detail += (f"零点的导数误差恒为零。固定 {f.x}=1，沿 {plus} 和 {minus} 误差绝对值达到该界，"
                   f"故所有点逐点收敛也要求 {condition}。")
    if numeric:
        detail += "本次给定幂下导数" + ("一致收敛。" if uniform else "不一致收敛。")
    if "pullback" in observations:
        detail += observations["pullback"]["detail"]
    detail += "尚未推广到函数空间，那里需另核对微分概念、算子范数和逆算子的一致有界性。"
    return _reply(task, "proof_candidate", detail,
                  {"kind": "criterion", "condition": condition, "uniform": uniform,
                   "derivative_sup": bound, "uses": [r["source_ref"] for r in observations.values()]})


def _solve(task):
    context = task["context"]
    if {context["id"], task["target"]}.intersection(task.get("invalidated", [])):
        return _gap(task, "目标或上下文已失效，需要重新确认假设。")
    params = context.get("parameters", {})
    scope = params.get("scope")
    if scope not in ("implication", "criterion", "abstract"):
        return _gap(task, params.get("reason", "需宿主按当前假设分析此问题。"))
    history = task["history"]
    question = task["statement"]
    if digest(question) == params["question_digest"]:
        # Re-read the scheduled statement, never a fixed question or future task.
        expected = specification(question)["snapshot"][0]
        if any(context[k] != expected[k] for k in ("assumptions", "parameters")):
            return _gap(task, "冻结条件与原始问题不匹配。")
        _, family = request(question)
        if scope != "criterion":
            return _challenge(task, family, scope == "abstract")
    else:
        changes = [r for r in history if r.get("revision_statement") == question
                   or r.get("revision") == task["target"]]
        if not changes or scope == "criterion":
            return _gap(task, "当前修订与保存的反例不匹配。")
        challenge = changes[-1]
        if challenge["target"] == task["target"] or challenge["type"] != "counterexample_candidate":
            return _gap(task, "版本与反例不匹配。")
        original = Family(**params["family"]) if "family" in params else Family()
        expected = _challenge(dict(task, target=challenge["target"]), original, scope == "abstract")
        if challenge.get("recorded_digest") == digest(expected):
            challenge = expected
        if expected != challenge or expected["revision_statement"] != question:
            return _gap(task, "反例来源或内容与重算结果不符。")
        family = parse_family(question)
        if scope == "abstract":
            d = derivative(family)
            if (family.slope != "0" or d["derivative_sup"] != "h"
                    or challenge["artifact"]["witness"]["derivative_sup_norm"]["limit"] == "zero"):
                return _gap(task, "当前目标未满足修订后的界。")
            return _reply(task, "proof_candidate",
                          _minimizers(family) + f"链式法则给出 S_h'={d['value']}。"
                          f"三角因子绝对值至多为 1，故 sup|S_h'|={d['derivative_sup']}。仅适用于该族。",
                          {"kind": "bound", "derivative_sup": d["derivative_sup"]})
        if asdict(family) != params["family"]:
            return _gap(task, "版本中的模型已改变。")

    observations = {}
    for prior in history:
        if prior.get("target") != task["target"] or prior["type"] != "observation":
            continue
        kind = prior.get("kind") if "recorded_digest" in prior else prior.get("artifact", {}).get("kind")
        if kind in ("explicit", "implicit"):
            expected = _derivation(task, family, kind)
        elif kind == "pullback" and family.w and "explicit" in observations:
            expected = _pullback(task, family, observations["explicit"])
        else:
            return _gap(task, "有未核对的观察，请宿主检查来源。")
        if prior.get("recorded_digest") == digest(expected):
            prior = expected
        if expected != prior:
            return _gap(task, "观察与当前作用域的重算结果不一致。")
        observations[kind] = prior
    methods = ("implicit", "explicit") if task["method"] == "alternate" else ("explicit", "implicit")
    for kind in methods:
        if kind not in observations:
            return _derivation(task, family, kind)
    if family.w and "pullback" not in observations:
        return _pullback(task, family, observations["explicit"])
    return _criterion(task, family, observations)


def solve(task: dict) -> dict:
    """No progress on unsupported math or an incomplete history. Never approve."""
    try:
        return _solve(task)
    except (ValueError, KeyError, TypeError, ZeroDivisionError) as exc:
        return _gap(task, f"需宿主核对输入和依赖（{exc}）。")


# Session.run recognizes this executor even when invoked directly from Python.
solve.source = "local-calculus"
