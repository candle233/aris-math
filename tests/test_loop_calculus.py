"""The local executor receives only the scheduled obligation and past results."""
import copy
from fractions import Fraction
import json
import random

import pytest

from tools.math_loop import calculus


QUESTION = r"""
For $0<h\le1$, $x,v\in\mathbb R$, $p,q>0$, let
$$ K_h(v,x)=\frac{1}{2}\left(v-x-h^p\sin(x/h^q)\right)^2,
\qquad K(v,x)=\tfrac12(v-x)^2. $$
Does uniform convergence of minimizers of uniformly strongly convex losses
imply pointwise convergence of their derivatives?
Find a necessary and sufficient condition for the given family.
Compare two derivations and check the pullback $x(z)=z^3$.
"""
ABSTRACT = "光滑且关于 u 一致强凸的目标族，最优解映射一致收敛到可微极限，是否蕴含导数逐点收敛？"


def schedule(question):
    spec = calculus.specification(question)
    assert len(spec["snapshot"]) == 2
    context, goal = spec["snapshot"]
    assert goal["statement"] == question
    return {"target": "RandomName@31", "statement": question, "history": [],
            "context": context, "method": "test", "route": None, "budget": 6}


def advance(task):
    answer = json.loads(json.dumps(calculus.solve(copy.deepcopy(task))))
    assert answer["target"] == task["target"]
    assert not answer.get("proof_verdict")
    task["history"].append(answer)
    if "revision_statement" in answer:
        task.update(statement=answer["revision_statement"], target="RandomName@32")
    return answer


def test_search_and_bound_read_the_actual_revision():
    task = schedule(ABSTRACT)
    assert "sin" not in json.dumps(task)
    first = advance(task)
    assert first["type"] == "counterexample_candidate"
    assert first["artifact"]["witness"]["derivative_at_zero"]["limit"] == "one"
    assert "h^2" in first["revision_statement"]
    altered = copy.deepcopy(task)
    altered["statement"] = altered["statement"].replace("h^2", "h^3")
    assert advance(altered)["type"] == "no_progress"
    proof = advance(task)
    assert proof["type"] == "proof_candidate"
    assert proof["artifact"]["derivative_sup"] == "h"
    assert "cos" in proof["detail"]


def test_parameterized_criterion_and_degenerate_pullback():
    task = schedule(QUESTION)
    evidence = [advance(task) for _ in range(5)]
    assert [r["type"] for r in evidence] == [
        "counterexample_candidate", "observation", "observation", "observation", "proof_candidate"]
    witness, direct, implicit, chain, result = [r["artifact"] for r in evidence]
    assert witness["witness"]["a"] == witness["witness"]["b"]
    assert direct["kind"] == "explicit" and implicit["kind"] == "implicit"
    assert direct["needs"] == implicit["needs"] and direct["needs"]
    assert direct["derivative_sup"] == implicit["derivative_sup"] == "h^(p-q)"
    assert "K_" in evidence[2]["detail"] and "v" in evidence[2]["detail"]
    assert chain["kind"] == "pullback" and chain["jacobian_at_zero"] == "0"
    assert chain["compact_bound"] == "3*R^2*h^(p-q)"
    assert chain["detects_all_at_zero"] is False
    assert result["condition"] == "p>q"
    assert result["uniform"] is None
    assert "函数空间" in evidence[-1]["detail"]


def test_changed_evidence_is_not_silently_treated_as_a_proof_step():
    task = schedule(QUESTION)
    advance(task)
    advance(task)
    task["history"][-1]["artifact"]["derivative_sup"] = "0"
    assert advance(task)["type"] == "no_progress"


@pytest.mark.parametrize("a,b,exponent,uniform", [
    ("5/3", "2/3", "1", True), ("1/2", "3/2", "-1", False), ("5", "5", "0", False),
])
def test_exact_scales_and_nondegenerate_chain(a, b, exponent, uniform):
    q = r"""0<h<=1, u,theta in R. J_h(u,theta)=(u-2*theta-3*h^{%s}*sin(theta/h^{%s}))^2/2.
Determine uniform derivative convergence. theta(w)=2*w.""" % (a, b)
    task = schedule(q)
    obs = advance(task)
    assert obs["artifact"]["kind"] == "explicit"
    assert obs["artifact"]["exponent"] == exponent
    advance(task)
    chain = advance(task)["artifact"]
    assert chain["jacobian_at_zero"] == "2"
    assert chain["detects_all_at_zero"] is True
    result = advance(task)["artifact"]
    assert result["uniform"] is uniform
    assert result["derivative_sup"].startswith("3")


def test_cosine_needs_a_fixed_nonzero_point():
    task = schedule(QUESTION.replace("sin", "cos").replace("z^3", "z"))
    witness = advance(task)["artifact"]
    assert witness["point"] == "1"
    assert "pi" in witness["subsequence"]
    advance(task)
    advance(task)
    assert advance(task)["artifact"]["jacobian_at_zero"] == "1"


@pytest.mark.parametrize("unsupported", [
    "Does pointwise convergence imply uniform convergence?",
    QUESTION.replace("sin", "tan"),
    QUESTION.replace("p,q>0", "p,q<0"),
    QUESTION.replace("x,v\\in\\mathbb R", "x,v\\in[0,1]"),
    QUESTION.replace("z^3", "exp(z)"),
    QUESTION.replace("v-x", "v+x", 1),
    QUESTION.replace(r"\right)^2", r"\right)^4"),
])
def test_cannot_replace_unsupported_hypotheses_by_an_easier_problem(unsupported):
    assert advance(schedule(unsupported))["type"] == "no_progress"


@pytest.mark.parametrize("field", ["detail", "source_ref", "revision_statement", "artifact"])
def test_decline_tampered_challenge(field):
    task = schedule(QUESTION)
    first = advance(task)
    if field == "artifact":
        first[field]["witness"]["a"] = "13"
    else:
        first[field] += " changed"
    assert advance(task)["type"] == "no_progress"


def test_do_not_claim_a_fixed_benign_case_is_refuted():
    task = schedule(QUESTION.replace("p,q>0", "p=7/4,q=3/4"))
    challenge = advance(task)
    assert not challenge["artifact"]["in_family"]
    assert "通用" in challenge["detail"]
    assert advance(task)["artifact"]["derivative_sup"] == "h"
    advance(task)
    advance(task)
    assert advance(task)["artifact"]["uniform"] is True


def test_implicit_first_uses_independent_foc_and_handles_negative_scale():
    task = schedule(QUESTION.replace(r"-h^p\sin", r"+5h^p\sin").replace("z^3", "-3z"))
    task["method"] = "alternate"
    advance(task)
    first, second = advance(task)["artifact"], advance(task)["artifact"]
    assert first["kind"] == "implicit"
    assert first["partial"].startswith("-1+5*")
    assert second["kind"] == "explicit"
    assert second["partial"].startswith("1-5*")
    assert second["derivative_sup"] == first["derivative_sup"] == "5*h^(p-q)"
    chain = advance(task)["artifact"]
    assert chain["jacobian_at_zero"] == "-3"
    assert chain["infers_decay_at_zero"]
    assert advance(task)["type"] == "proof_candidate"


@pytest.mark.parametrize("question", [
    QUESTION + " Assume also $p>q$.",
    QUESTION + " Suppose $q<0$.",
    QUESTION + " Suppose $p=q$.",
    QUESTION.replace(r"\right)^2", r"\right)^2+h"),
    QUESTION.replace("z^3", "z^3-1"),
    QUESTION.replace("z^3", "z^2.5"),
    QUESTION.replace("0<h", "-1<h"),
    QUESTION.replace("x,v\\in\\mathbb R", "x,v\\in\\mathbb R^2"),
    r"0<h<=1, u,x in R, J_h(u,x)=(u-h*sin(x/h))^2/2. Is there a minimizer?",
    ABSTRACT + "另假设导数族等度连续。",
])
def test_unsupported_conditions_and_other_goals_are_preserved(question):
    task = schedule(question)
    assert advance(task)["type"] == "no_progress"
    assert task["statement"] == question


def test_changed_context_blocks_reuse_but_challenge_is_only_lineage():
    task = schedule(QUESTION)
    advance(task)
    task["invalidated"] = ["RandomName@31"]
    assert advance(task)["type"] == "observation"
    task["invalidated"].append(task["context"]["id"])
    assert advance(task)["type"] == "no_progress"


def test_cold_restart_with_real_scheduler(tmp_path):
    from tools.math_loop.session import Session

    project = tmp_path / "scalar test"
    session = Session(project, "oscillation")
    session.start(**calculus.specification(QUESTION))
    state = session.run(calculus.solve)
    assert state["status"] == "WAIT_REVIEW"
    assert state["steps"] == 5 and state["budget"]["steps_left"] == 1
    assert state["proof_verdict"] is None
    assert state["history"][-1]["artifact"]["uses"] == [
        row["source_ref"] for row in state["history"][1:-1]]
    assert Session(project, "oscillation").resume() == state


@pytest.mark.parametrize(("replace_a", "replace_b", "expected"), [
    ("2", "1", True), ("1", "2", False), ("p", "p", False), ("p", "1", None),
])
def test_replacing_exponents_keeps_redundant_positive_symbols(replace_a, replace_b, expected):
    question = QUESTION.replace("h^p", "h^" + replace_a).replace("h^q", "h^" + replace_b)
    task = schedule(question)
    for _ in range(4):
        advance(task)
    result = advance(task)
    assert result["type"] == "proof_candidate"
    assert result["artifact"]["uniform"] is expected


def test_derivative_error_respects_rational_sign_and_exponent():
    question = ("0<h<=1, y,u in R. L_h(u,y)=(u+3/5*y+2/7*h^(3/2)*cos(y/h^(1/2)))^2/2. "
                "Determine uniform derivative convergence.")
    task = schedule(question)
    explicit = advance(task)["artifact"]
    implicit = advance(task)["artifact"]
    assert explicit["partial"] == "-3/5+2/7*h*sin(y/h^(1/2))"
    assert implicit["partial"] == "3/5-2/7*h*sin(y/h^(1/2))"
    assert advance(task)["artifact"]["derivative_sup"] == "2/7*h"


@pytest.mark.parametrize("question", [
    QUESTION.replace(r"\right)^2", r"\right)^2\cdot x"),
    QUESTION.replace("h^p", "h^3/2").replace("p,q>0", "q>0"),
    QUESTION + " A second map is x(z)=z.",
])
def test_ambiguous_precedence_or_multiple_maps_go_to_host(question):
    assert advance(schedule(question))["type"] == "no_progress"


@pytest.mark.parametrize("question", [
    "在一致强凸目标族中，导数逐点收敛是否蕴含最优解映射一致收敛？",
    "在一致强凸目标族中，最优解不一致收敛能否保证导数逐点收敛？",
    "Under strong convexity, does derivative convergence imply uniform convergence of minimizers?",
    QUESTION.replace("uniform convergence", "lack of uniform convergence"),
    ABSTRACT.replace("导数", "二阶导数"),
    ABSTRACT.replace("导数逐点", "导数几乎处处"),
])
def test_inverse_negative_or_stronger_targets_do_not_reuse_the_same_witness(question):
    assert advance(schedule(question))["type"] == "no_progress"


def test_generated_families_with_permuted_variables():
    rng = random.Random(12587)
    for _ in range(24):
        u, x, w = rng.sample("tuvxyz", 3)
        m = rng.randrange(-4, 5)
        c = rng.choice((-3, -2, 1, 4, 8))
        trig = rng.choice(["sin", "cos"])
        a, b = [Fraction(rng.randrange(1, 7), rng.randrange(1, 7)) for _ in range(2)]
        scale = rng.choice((-7, -1, 1, 6))
        degree = rng.randrange(1, 8)
        problem = (f"0<h<=1, {u},{x} in R. L_h({u},{x})="
                   f"({u}{-m:+d}*{x}{-c:+d}*h^({a})*{trig}({x}/h^({b})))^2/2. "
                   f"Determine derivative convergence. {x}({w})={scale}*{w}^{degree}.")
        task = schedule(problem)
        task["method"] = rng.choice(("derive", "alternate"))
        first, second, chain, last = [advance(task)["artifact"] for _ in range(4)]
        assert last["uniform"] is (a > b)
        assert first["exponent"] == str(a - b)
        assert second["value"] == first["value"]
        assert chain["jacobian_at_zero"] == str(scale if degree == 1 else 0)
        assert chain["infers_decay_at_zero"] is (degree == 1 and trig == "sin")


def test_an_inconsistent_scale_check_cannot_spin_or_propose_a_bound(monkeypatch):
    scales = calculus._scales
    probes = []

    def unchanged(a, b):
        probes.append((a, b))
        assert len(probes) <= 4
        return scales(1, 1)

    monkeypatch.setattr(calculus, "_scales", unchanged)
    assert advance(schedule(ABSTRACT))["type"] == "no_progress"


def test_cosine_with_symbolic_frequency_completes_and_does_not_use_zero_as_a_witness():
    task = schedule(QUESTION.replace("sin", "cos"))
    results = [advance(task) for _ in range(5)]
    assert results[0]["artifact"]["point"] == "1"
    assert results[-1]["type"] == "proof_candidate"
    assert results[-1]["artifact"]["condition"] == "p>q"
    assert "零点的导数误差恒为零" in results[-1]["detail"]
    assert "1/q" in results[-1]["detail"]
