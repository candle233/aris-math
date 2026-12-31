"""Regression cases exercising the real planner, cold journal and calculation subprocesses."""

import importlib.util
import json
import pytest

from tools.math_loop.observations import Probe
from tools.math_loop.session import Session


def start(root, *, nested=False):
    def row(kind, key, **fields):
        return dict(kind=kind, id=key, name=key, ctx="C@1", **fields)

    graph = [
        row("context", "C@1", logic="classical", assumptions=["real x"]),
        row("goal", "T@1", statement="Check the claim on its whole stated domain."),
    ]
    if nested:
        graph.extend(
            [
                row("goal", "G@1", statement="Continuity at zero"),
                row("goal", "L@1", statement="Lipschitz at zero"),
                row("goal", "H@1", statement="Holder exponent 1/2"),
                row("route", "Top@1", head="T@1", needs=["G@1"]),
                row("route", "A@1", head="G@1", needs=["L@1"]),
                row("route", "B@1", head="G@1", needs=["H@1"]),
            ]
        )
    s = Session(root, "trial")
    s.start("C@1", "T@1", graph)
    return s


def test_block_only_failed_nested_edge_and_rebuild_parent(tmp_path):
    s = start(tmp_path, nested=True)
    task = s.dispatch()
    assert task["target"] == "L@1"
    s.observe(
        "lipschitz",
        dict(
            type="route_blocked",
            target="L@1",
            route=task["route"],
            detail="sqrt(x)/x diverges as x decreases to zero",
        ),
        **s.binding(task),
    )
    s = Session(tmp_path, "trial")
    assert s.status()["blocked_routes"] == ["A@1"]
    h = s.dispatch()
    assert (h["target"], h["route"], h["route_path"]) == ("H@1", "B@1", ["Top@1", "B@1"])
    s.observe(
        "holder", dict(type="proof_candidate", target="H@1", detail="sqrt(x) = x^(1/2)"), **s.binding(h)
    )
    g = s.dispatch()
    assert (g["target"], g["method"], g["route"]) == ("G@1", "check_rule", "B@1")
    assert any(d["id"] == "H@1" for d in g["dependencies"])


def test_real_numeric_witness_gets_checked_before_deriving(tmp_path):
    s = start(tmp_path)
    spec = tmp_path / "numeric.json"
    spec.write_text(
        json.dumps(
            dict(
                context="C@1",
                goal="T@1",
                params=dict(
                    variables={"x": [0, 1]}, claim=dict(lhs="x*(1-x)", op="<=", rhs="0.24"), samples=80
                ),
            )
        )
    )
    state = s.run(Probe("numeric", "counterexample_search", spec), limit=1)
    assert state["history"][0]["artifact"]["status"] == "COUNTEREXAMPLE_WITNESS_FOUND"
    assert state["next_action"]["method"] == "recheck"
    assert state["proof_verdict"] is None


@pytest.mark.parametrize(
    "op,params,status",
    [
        ("identity", dict(lhs="x/x", rhs="1"), "SYMBOLIC_DOMAIN_UNRESOLVED"),
        ("identity", dict(lhs="(x^2-1)/(x-1)", rhs="x+1"), "SYMBOLIC_DOMAIN_UNRESOLVED"),
        ("identity", dict(lhs="log(x)-log(x)", rhs="0"), "SYMBOLIC_DOMAIN_UNRESOLVED"),
        ("identity", dict(lhs="x/x", rhs="1", symbols={"x": {"positive": True}}), "SYMBOLIC_IDENTITY_HOLDS"),
        ("limit", dict(expr="sin(1/x)", var="x", point="0"), "SYMBOLIC_LIMIT_UNRESOLVED"),
        ("limit", dict(expr="1/x", var="x", point="0"), "SYMBOLIC_LIMIT_UNRESOLVED"),
        ("limit", dict(expr="sin(x)/x", var="x", point="0"), "SYMBOLIC_LIMIT_COMPUTED"),
        ("derivative", dict(expr="x/x", var="x", expected="0"), "SYMBOLIC_DOMAIN_UNRESOLVED"),
    ],
)
def test_sympy_distinguishes_scope_and_undecided_limits(tmp_path, op, params, status):
    if importlib.util.find_spec("sympy") is None:
        pytest.skip("requires SymPy")
    s = start(tmp_path)
    spec = tmp_path / "expr.json"
    spec.write_text(json.dumps(dict(context="C@1", goal="T@1", params={"symbols": ["x"], **params})))
    v = s.run(Probe("sympy", op, spec), limit=1)
    assert v["history"][0]["detail"] == status
    if status.endswith("UNRESOLVED"):
        assert v["history"][0]["type"] == "gap"
        assert v["next_action"]["method"] == "decompose"
    assert v["proof_verdict"] is None


def test_derivative_cannot_treat_implicit_variable_as_a_constant(tmp_path):
    if importlib.util.find_spec("sympy") is None:
        pytest.skip("requires SymPy")
    s = start(tmp_path)
    spec = tmp_path / "no-symbols.json"
    spec.write_text(
        json.dumps(dict(context="C@1", goal="T@1", params=dict(expr="x^2", var="x", expected="0")))
    )
    state = s.run(Probe("sympy", "derivative", spec), limit=1)
    assert state["history"][0]["detail"] == "SYMBOLIC_DERIVATIVE_MISMATCH"


def test_nested_cycle_is_not_a_valid_shortcut_to_an_ancestor(tmp_path):
    s = start(tmp_path, nested=True)
    rows = s.snapshot()
    # L depends on G through another node, and G already depends on L.
    for head, need in (("L@1", "J@1"), ("J@1", "G@1")):
        rows.append(dict(kind="route", id="from-" + head, name=head, head=head, needs=[need], ctx="C@1"))
    rows.append(dict(kind="goal", id="J@1", statement="Another reduction", name="J", ctx="C@1"))
    alt = Session(tmp_path, "nested-cycle")
    v = alt.start("C@1", "T@1", rows)
    assert v["cycle_example"]
    assert v["next_action"]["route_path"] == ["Top@1", "B@1"]
    assert v["next_action"]["target"] == "H@1"


def test_review_and_repair_keep_the_full_proof_path(tmp_path):
    s = start(tmp_path, nested=True)
    s.automate()
    t = s.dispatch()
    s.observe(
        "candidate", dict(type="proof_candidate", target="L@1", detail="Try a local bound"), **s.binding(t)
    )
    review = s.dispatch()
    assert review["route_path"] == ["Top@1", "A@1"]
    s.observe(
        "critic",
        dict(
            type="review",
            verdict="REVISE",
            target="L@1",
            detail="Check zero",
            checks=dict(domain="gap", quantifiers="ok", assumptions="ok", argument="ok", limits="na"),
            issues=["check the origin"],
        ),
        **s.binding(review),
    )
    assert Session(tmp_path, "trial").dispatch()["route_path"] == ["Top@1", "A@1"]
