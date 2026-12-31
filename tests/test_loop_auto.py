"""End-to-end unattended math runs. The test worker is a separate offline process."""

import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

from tools.math_loop.session import Session

DRIVER = Path(__file__).resolve().parents[1] / "tools/aris_math.py"
QUESTION = "For every real x, is x^2 >= 0?"


def cli(root, *args, name="job", ok=True):
    p = subprocess.run(
        [sys.executable, "-B", DRIVER, "--root", root, "--run", name, *args], capture_output=True, timeout=35
    )
    if not ok:
        assert p.returncode != 0
        return p.stderr
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


@pytest.fixture
def worker(tmp_path):
    path = tmp_path / "worker with spaces.py"
    path.write_text(
        """
import json, sys
msg = json.load(sys.stdin)
t = msg["task"]
phase = t["method"]
mode = sys.argv[1]
out = {"type": "proof_candidate", "detail": "For x < 0 multiply -x by itself; otherwise multiply x by itself."}
if phase == "review":
    assert mode != "author"
    candidate = t["candidate"]
    bad = "only positive" in candidate["detail"] or mode == "reject"
    out = dict(type="review", verdict="REVISE" if bad else "PASS",
               detail="Missing negative case" if bad else "All real signs covered",
               issues=["handle x<0"] if bad else [],
               checks=dict(domain="ok", quantifiers="ok", assumptions="ok",
                           argument="gap" if bad else "ok", limits="na"))
    if mode == "faulty":
        out["checks"]["quantifiers"] = "gap"
    if mode == "partial":
        del out["checks"]["domain"]
elif phase == "repair":
    assert mode != "critic" and t["critique"]["issues"] == ["handle x<0"]
    out["detail"] += " Revision " + str(t["attempt"])
elif phase == "propose":
    out = dict(type="directions", detail="Compare generalizations", options=[
        dict(statement="Show x^4 >= 0.", value=1, feasibility=5, rationale="repetition"),
        dict(statement="Show x^2+y^2 >= 2*x*y for real x,y.", value=5, feasibility=4,
             rationale="apply to differences")])
elif mode == "probe" and t["attempt"] == 1:
    out = dict(type="probe", tool="numeric", action="counterexample_search",
               params=dict(variables={"x":[0,1]},claim=dict(lhs="x*(1-x)",op="<=",rhs="0.24"),samples=50))
elif mode == "probe":
    assert phase == "recheck"
    out = dict(type="counterexample_candidate",detail="x=1/2 yields 1/4 > 0.24.")
elif mode == "silent":
    print("no usable result")
    sys.exit()
elif mode == "slow":
    import time
    time.sleep(10)
elif mode == "delegated":
    out = dict(type="probe",tool="lean4",action="typecheck",params={"code":"#check Nat"})
elif mode == "split" and t["target"] == "T@1":
    if phase != "check_rule":
        out = dict(type="decomposition",detail="reduce",rule="apply lemma",
                   subgoals=[dict(id="L@1",statement="Squares of real numbers are nonnegative.")])
elif t["target"] != "T@1":
    out = dict(type="proof_candidate",detail="Expand (x-y)^2 >= 0.")
print(json.dumps(out))
""",
        encoding="utf8",
    )

    def cmd(mode):
        return json.dumps([sys.executable, "-B", str(path), mode])

    return cmd


def test_draft_rejection_repair_fresh_review_restart_and_ranked_direction(tmp_path, worker):
    draft = tmp_path / "draft.md"
    draft.write_text("only positive x was checked")
    opts = ["--worker-command", worker("author"), "--review-command", worker("critic")]
    before = cli(
        tmp_path,
        "auto",
        "--question",
        QUESTION,
        "--draft-file",
        draft,
        "--directions",
        "1",
        "--max-steps",
        "9",
        "--batch",
        "2",
        *opts,
    )
    assert before["steps"] == 2 and before["next_action"]["method"] == "repair"
    assert before["history"][1]["verdict"] == "REVISE"
    state = cli(tmp_path, "auto", *opts)
    assert state["status"] == "WAIT_REVIEW" and state["proof_verdict"] is None and not state["current_reuse"]
    assert [e["method"] for e in state["events"]][1:] == [
        "review",
        "repair",
        "review",
        "propose",
        "falsify",
        "review",
    ]
    assert len(state["automation"]["completed"]) == 2
    assert state["goals"][state["active_goal"]]["statement"] == "Show x^2+y^2 >= 2*x*y for real x,y."
    assert state["goals"]["T@1"]["statement"] == QUESTION
    assert state["budget"]["steps_left"] == 2
    assert cli(tmp_path, "auto", *opts)["steps"] == 7
    assert cli(tmp_path, "resume")["automation"] == state["automation"]
    report = Path(state["handoff"]).with_name("research.md").read_text(encoding="utf8")
    assert "handle x<0" in report and "Expand (x-y)" in report and "Revision 3" in report


def test_subgoals_also_go_to_review(tmp_path, worker):
    state = cli(
        tmp_path, "auto", "--question", QUESTION, "--directions", "0", "--worker-command", worker("split")
    )
    assert state["dispatch_targets"] == ["T@1", "L@1", "L@1", "T@1", "T@1"]
    assert [e["method"] for e in state["events"]][-3:] == ["review", "check_rule", "review"]


@pytest.mark.parametrize("mode", ["reject", "faulty", "partial", "silent", "delegated"])
def test_bad_or_missing_review_and_unsafe_probes_cannot_advance(tmp_path, worker, mode):
    v = cli(
        tmp_path,
        "auto",
        "--question",
        QUESTION,
        "--worker-command",
        worker(mode),
        "--directions",
        "0",
        "--max-repairs",
        "1",
        "--max-steps",
        "10",
    )
    assert v["status"] == "WAIT_HUMAN" and not v["current_reuse"]
    assert v["steps"] <= 4 and not v["automation"]["completed"]
    if mode == "reject":
        assert [x["method"] for x in v["events"]][-3:] == ["review", "repair", "review"]
        assert "repair_limit" in v["stop_reasons"]
    else:
        assert "retry_limit" in v["stop_reasons"]


def test_model_can_request_a_real_bounded_probe_and_recheck_witness(tmp_path, worker):
    v = cli(
        tmp_path,
        "auto",
        "--question",
        "x*(1-x)<=0.24 on [0,1]?",
        "--directions",
        "0",
        "--worker-command",
        worker("probe"),
    )
    assert v["events"][0]["detail"] == "COUNTEREXAMPLE_WITNESS_FOUND"
    assert v["history"][1]["type"] == "counterexample_candidate"
    assert v["events"][2]["method"] == "review" and not v["current_reuse"]


def test_budget_applies_to_review_and_cannot_restart_or_refresh(tmp_path, worker):
    opt = ["--worker-command", worker("author")]
    cli(tmp_path, "start", "--question", QUESTION, "--max-steps", "1")
    v = cli(tmp_path, "auto", *opt)
    assert v["status"] == "BUDGET" and v["steps"] == 1
    assert cli(tmp_path, "auto", *opt)["steps"] == 1
    cli(tmp_path, "auto", "--question", QUESTION, "--max-steps", "9", *opt, ok=False)


def test_detached_schedule_pauses_and_cancel_stops_wakeup(tmp_path, worker):
    result = cli(
        tmp_path,
        "auto",
        "--question",
        QUESTION,
        "--worker-command",
        worker("author"),
        "--interval",
        "4",
        "--detach",
    )
    assert result["pid"] > 0
    session = Session(tmp_path, "job")
    for _ in range(100):
        if session.status()["steps"] == 1:
            break
        time.sleep(0.1)
    assert session.status()["steps"] == 1
    session.cancel("stop")
    for _ in range(100):
        if (session.folder / "worker.json").exists():
            if json.loads((session.folder / "worker.json").read_bytes())["state"] == "CANCELLED":
                break
        time.sleep(0.1)
    assert json.loads((session.folder / "worker.json").read_bytes())["state"] == "CANCELLED"
    assert session.status()["steps"] == 1


def test_provider_is_pinned_and_full_previous_result_reaches_extension(tmp_path, worker):
    options = ["--worker-command", worker("author"), "--review-command", worker("critic")]
    partial = cli(tmp_path, "auto", "--question", QUESTION, "--batch", "3", "--directions", "1", *options)
    assert partial["next_action"]["method"] == "falsify"
    cli(tmp_path, "auto", "--worker-command", worker("reject"), "--batch", "1", ok=False)
    s = Session(tmp_path, "job")
    assert s.status()["steps"] == 3
    task = s.dispatch()
    assert task["parent_result"]["candidate"]["detail"] == partial["history"][0]["detail"]
    assert task["parent_result"]["status"] == "pending_formal_review"


def test_recover_written_response_and_never_duplicate_pending_request(tmp_path, worker):
    options = ["--worker-command", worker("author")]
    cli(tmp_path, "auto", "--question", QUESTION, "--batch", "1", *options)
    s = Session(tmp_path, "job")
    task = s.dispatch("auto-worker")
    parked = cli(tmp_path, "auto", *options)
    assert parked["steps"] == 1 and parked["pending"]["action_id"] == task["action_id"]
    receipt = {
        "binding": s.binding(task),
        "tokens": 22,
        "elapsed_ms": 9,
        "reply": dict(
            type="review",
            target="T@1",
            verdict="PASS",
            detail="verified signs",
            checks=dict(domain="ok", quantifiers="ok", assumptions="ok", argument="ok", limits="na"),
            issues=[],
        ),
    }
    (s.folder / "ready.json").write_text(json.dumps(receipt), encoding="utf8")
    state = cli(tmp_path, "auto", *options)
    assert state["steps"] == 2 and state["status"] == "WAIT_REVIEW"
    assert state["events"][1]["cost"]["tokens"] == 22
    assert cli(tmp_path, "auto", *options)["steps"] == 2


def test_cannot_replace_the_active_quantifier_or_domain_during_research(tmp_path):
    cli(tmp_path, "start", "--context-id", "A@1", "--question", QUESTION)
    s = Session(tmp_path, "job")
    s.automate()
    task = s.dispatch()
    with pytest.raises(ValueError):
        s.observe(
            "weaken",
            dict(
                type="proof_candidate",
                target="T@1",
                detail="true on a subset",
                quantifiers=["exists"],
                domain="positive reals",
            ),
            **s.binding(task),
        )
    assert s.status()["pending"] == task


def test_tool_timeout_is_not_a_discovery(tmp_path, worker):
    v = cli(tmp_path, "auto", "--question", QUESTION, "--worker-command", worker("slow"), "--timeout", "0.15")
    assert v["steps"] == 1 and v["findings"] == 0
    assert v["stop_reasons"] == ["unknown_execution"]
    assert v["proof_verdict"] is None


def test_changed_premise_stops_pending_automatic_critique(tmp_path, worker):
    cli(tmp_path, "auto", "--question", QUESTION, "--batch", "1", "--worker-command", worker("author"))
    s = Session(tmp_path, "job")
    state = s.changed("invalidate", "Math@1")
    assert state["next_action"] is None and "stale_candidate" in state["stop_reasons"]
    assert not state["current_reuse"]


def test_controlled_repair_decline_kept_as_a_scientific_stall(tmp_path):
    cli(tmp_path, "start", "--context-id", "A@1", "--question", QUESTION)
    s = Session(tmp_path, "job")
    s.automate(max_repairs=1)
    for number, reply in enumerate(
        [
            dict(type="proof_candidate", detail="True for positive x"),
            dict(
                type="review",
                verdict="REVISE",
                detail="Missing case",
                issues=["Missing negative case"],
                checks=dict(domain="gap", quantifiers="ok", assumptions="ok", argument="gap", limits="na"),
            ),
            dict(type="no_progress", detail="No justification for negative x"),
        ]
    ):
        task = s.dispatch()
        state = s.observe(f"event-{number}", dict(reply, target="T@1"), **s.binding(task))
    assert "repair_limit" in state["stop_reasons"] and state["steps"] == 3
    assert not state["automation"]["completed"]


def test_each_direction_has_a_separate_formal_handoff(tmp_path, worker):
    v = cli(
        tmp_path, "auto", "--question", QUESTION, "--directions", "1", "--worker-command", worker("joint")
    )
    folder = Path(v["handoff"]).parent
    first, second = v["automation"]["completed"]
    assert first["target"] == "T@1" and first["target"] != second["target"]
    for item in [first, second]:
        path = folder / "candidates" / f"{item['candidate_step']}.json"
        packet = json.loads(path.read_bytes())
        target = packet["audit_target"]["goal"]
        assert target["id"] == item["target"]
        assert target["statement"] == v["goals"][item["target"]]["statement"]
        assert packet["candidate"] == v["history"][item["candidate_step"] - 1]
        assert packet["advisory_review"] == v["history"][item["review_step"] - 1]
        assert packet["proof_verdict"] is None and not packet["current_reuse"]


def test_draft_does_not_skip_a_nested_obligation_or_consume_the_wrong_budget(tmp_path, worker):
    draft = tmp_path / "draft.md"
    draft.write_text("proof for main goal", encoding="utf8")
    ctx = "C@1"
    spec = dict(
        context=ctx,
        goal="T@1",
        snapshot=[
            dict(id=ctx, kind="context", ctx=ctx, logic="classical", assumptions=["real x"], name="real"),
            dict(id="T@1", kind="goal", ctx=ctx, name="T", statement=QUESTION),
            dict(id="L@1", kind="goal", ctx=ctx, name="L", statement="x*x >= 0"),
            dict(id="R@1", kind="route", ctx=ctx, name="R", head="T@1", needs=["L@1"]),
        ],
    )
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec), encoding="utf8")
    cli(
        tmp_path,
        "auto",
        "--spec",
        path,
        "--draft-file",
        draft,
        "--batch",
        "1",
        "--worker-command",
        worker("joint"),
        ok=False,
    )
    assert not cli(tmp_path, "status")["dispatch_targets"]


def test_an_existing_unreviewed_proof_can_enter_the_repair_cycle(tmp_path, worker):
    cli(tmp_path, "start", "--question", QUESTION, "--context-id", "A@1")
    s = Session(tmp_path, "job")
    task = s.dispatch()
    s.observe("old", dict(type="proof_candidate", target="T@1", detail="only positive x"), **s.binding(task))
    assert s.status()["status"] == "WAIT_REVIEW"
    state = cli(tmp_path, "auto", "--worker-command", worker("joint"))
    assert state["automation"]["completed"][0]["candidate_step"] == 3
    assert state["history"][1]["verdict"] == "REVISE"
    assert state["history"][3]["verdict"] == "PASS"


def test_superseded_candidate_does_not_discharge_a_shared_lemma(tmp_path):
    from tests.test_loop_semantics import start

    s = start(tmp_path, nested=True)
    s.automate(max_repairs=1)
    t = s.dispatch()
    s.observe("arg", dict(type="proof_candidate", target="L@1", detail="Unjustified claim"), **s.binding(t))
    assert s.status()["next_action"]["method"] == "review"
    for i, reply in enumerate(
        [
            dict(
                type="review",
                verdict="REVISE",
                detail="gap",
                issues=["missing"],
                checks=dict(domain="ok", quantifiers="ok", assumptions="ok", argument="gap", limits="na"),
            ),
            dict(type="no_progress", detail="still blocked"),
        ]
    ):
        t = s.dispatch()
        s.observe("answer-" + str(i), dict(reply, target="L@1"), **s.binding(t))
    assert not s.status()["automation"]["completed"]
    v = s.reopen("new", "Revisit the failed premise")
    assert v["next_action"]["target"] == "L@1"


def test_opt_in_library_warns_about_reversed_quantifiers_and_never_uses_http(tmp_path, monkeypatch):
    from tools.math_rag import KnowledgeStore

    source = tmp_path / "note.tex"
    source.write_text(
        r"\begin{theorem}[Pointwise Estimate]\label{thm:pw}"
        r"For every t there exists a constant C such that $f(t) \leq C$.\end{theorem}"
    )
    path = tmp_path / ".aris/knowledge/math_kb.sqlite"
    with KnowledgeStore(path, embed_url="") as db:
        db.ingest(source, doc_id="TEST")
    original = path.read_bytes()
    monkeypatch.setenv("MATH_RAG_EMBED_URL", "invalid://network-must-stay-off")
    for run, active in [("local", True), ("private", False)]:
        cli(
            tmp_path,
            "start",
            "--context-id",
            "Real@1",
            "--question",
            "Pointwise Estimate. There exists C for every t, f(t)<=C?",
            name=run,
        )
        s = Session(tmp_path, run)
        s.automate(local_literature=active)
        t = s.dispatch()
        assert t["quantifier_order"] == ["exists", "forall"]
        if active:
            hit = t["literature_hints"][0]
            assert hit["reference"].startswith("TEST@1/")
            assert hit["screen"] == "INAPPLICABLE" and hit["quantifier_mismatch"]
            assert hit["proof_verdict"] is None
            assert Session(tmp_path, run).resume()["pending"] == t
        else:
            assert "literature_hints" not in t
    assert path.read_bytes() == original


def test_fresh_reviewer_sees_current_candidate_without_prior_verdict(tmp_path):
    cli(tmp_path, "start", "--question", QUESTION, "--context-id", "A@1")
    s = Session(tmp_path, "job")
    s.automate()
    first = s.dispatch()
    assert "review" not in first["expected"]["type"]
    s.observe("draft", dict(type="proof_candidate", target="T@1", detail="first draft"), **s.binding(first))
    reviewer = s.dispatch()
    assert reviewer["expected"]["type"] == ["review"]
    s.observe(
        "reject",
        dict(
            type="review",
            target="T@1",
            detail="incomplete",
            verdict="REVISE",
            issues=["fill this gap"],
            checks=dict(domain="ok", assumptions="ok", quantifiers="ok", argument="gap", limits="na"),
        ),
        **s.binding(reviewer),
    )
    repair = s.dispatch()
    assert repair["critique"]["verdict"] == "REVISE"
    s.observe(
        "revision", dict(type="proof_candidate", target="T@1", detail="corrected draft"), **s.binding(repair)
    )
    again = s.dispatch()
    assert again["candidate"]["detail"] == "corrected draft"
    assert "first draft" not in json.dumps(again)
    assert "REVISE" not in json.dumps(again)
    assert Session(tmp_path, "job").resume()["pending"] == again
