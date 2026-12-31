"""Exercise the production scheduler with pluggable executors and real storage."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import random
import sqlite3
import subprocess
import sys

import pytest

from tools.math_loop.session import Session, Replay


def spec():
    return {"context": "Space@1", "goal": "Claim@1", "max_steps": 6, "snapshot": [
        {"id": "Space@1", "ctx": "Space@1", "kind": "context", "name": "quadratics",
         "logic": "classical", "assumptions": ["0<h<=1", "parameter in R"]},
        {"id": "Claim@1", "ctx": "Space@1", "kind": "goal", "name": "differentiation",
         "statement": "Does uniform convergence of strongly convex minimizers imply derivative convergence?"}
    ]}


def event(i, kind="no_progress", **fields):
    return {"event_id": str(i), "reply": {"type": kind, **fields}}


def test_revision_drives_next_request_and_waits(tmp_path):
    s = Session(tmp_path, "paper")
    s.start(**spec())
    revision = "Bound the derivative for a squared loss with center h^2 sin(theta/h)."
    replies = Replay([
        event(1, "counterexample_candidate", target="Claim@1", detail="h sin(theta/h) has slope 1 at 0.",
              revision_statement=revision),
        event(2, "proof_candidate", target="Claim@2", detail="The chain rule gives h cos(theta/h)."),
        event(3),
    ])
    result = s.run(replies)
    assert result["dispatch_targets"] == ["Claim@1", "Claim@2"]
    assert replies.tasks[1]["statement"] == revision
    assert result["status"] == "WAIT_REVIEW" and result["proof_verdict"] is None
    assert Session(tmp_path, "paper").resume()["steps"] == 2


def start(root, run="trial", **options):
    session = Session(root, run)
    session.start(**{**spec(), **options})
    return session


def graph_spec():
    initial = spec()
    rows = initial["snapshot"]
    for name in ("prior", "common", "left", "right", "later"):
        rows.append(dict(kind="goal", ctx=initial["context"], id=name+"@1",
                         name=name, statement="show " + name))
    for name, head, needs in [("a", "Claim", ["common", "left"]),
                              ("b", "Claim", ["common", "right"]),
                              ("c", "later", ["Claim"])]:
        rows.append(dict(kind="route", ctx=initial["context"], id=name+"@1",
                         name=name, head=head+"@1", needs=[n+"@1" for n in needs]))
    return initial


def test_dispatch_is_causal_and_not_scripted(tmp_path):
    traces = []
    for i, result in enumerate([
        event(1, "counterexample_candidate", target="Claim@1", detail="sin", revision_statement="Fix a>b"),
        event(1, "proof_candidate", target="Claim@1", detail="candidate"),
        event(1)
    ]):
        s = start(tmp_path, f"run{i}", memory=False)
        replies = Replay([result, event(2)])
        s.run(replies)
        traces.append(replies.tasks)
    assert len({t[0]["input_digest"] for t in traces}) == 1
    assert [len(t) for t in traces] == [2, 1, 2]
    assert traces[0][1]["input_digest"] != traces[2][1]["input_digest"]
    assert traces[0][1]["target"] == "Claim@2" and traces[2][1]["target"] == "Claim@1"


def test_stall_changes_actual_request_and_survives_resumption(tmp_path):
    s = start(tmp_path)
    details = dict(target="Claim@1", detail="identical   observation", source_ref="extract@1")
    first = event(1, "observation", **details)
    s.run(Replay([first, first, event(2, "observation", **{**details, "detail": "identical observation"})]))
    assert s.status()["steps"] == 2 and s.status()["findings"] == 1
    s.run(Replay([event(3)]))
    assert Session(tmp_path, "trial").resume()["pivot"] == "structural"
    tail = Replay([event(4), event(5), event(6)])
    state = s.run(tail)
    assert [task["method"] for task in tail.tasks] == ["decompose", "alternate"]
    assert state["status"] == "WAIT_HUMAN" and state["steps"] == 5
    with pytest.raises(ValueError, match="event ID conflict"):
        s.run(Replay([event(1)]))
    assert s.status()["steps"] == 5


def test_new_run_reorders_a_failed_route_only_in_the_same_context(tmp_path):
    data = graph_spec()
    s = start(tmp_path, **data)
    assert s.status()["next_action"]["target"] == "common@1"
    s.run(Replay([event("blocked", "route_blocked", route="a@1",
                        target="common@1", detail="induction not applicable")]))
    random.Random(17).shuffle(data["snapshot"])
    on = start(tmp_path, "with-memory", **data).status()
    off = start(tmp_path, "without", memory=False, **data).status()
    assert on["next_route"] == "b@1" and on["memory_used"] == ["trial/blocked"]
    assert off["next_route"] == "a@1" and off["memory_used"] == []
    next(r for r in data["snapshot"] if r["kind"] == "context")["assumptions"] = ["h can vanish"]
    changed = start(tmp_path, "changed", **data).status()
    assert changed["memory_used"] == [] and changed["next_route"] == "a@1"


def test_nested_changes_affect_only_real_dependencies(tmp_path):
    s = start(tmp_path, **graph_spec())
    assert s.changed("one", "prior@1")["downstream_recheck"] == []
    state = s.changed("two", "left@1")
    assert state["downstream_recheck"] == ["Claim@1", "later@1"]
    assert not state["invalidated_goals"] and state["available_routes"] == ["b@1"]
    state = s.changed("three", "common@1")
    assert state["invalidated_goals"] == ["Claim@1", "later@1"] and not state["available_routes"]


def test_premise_first_and_rule_itself_needs_review(tmp_path):
    s = start(tmp_path)
    parts = [{"id": "p@1", "statement": "P"}, {"id": "q@1", "statement": "Q"}]
    r = Replay([event("d", "decomposition", target="Claim@1", detail="split", subgoals=parts, rule="P and Q"),
                event("p", "proof_candidate", target="p@1", detail="candidate P"),
                event("q", "proof_candidate", target="q@1", detail="candidate Q"),
                event("h", "proof_candidate", target="Claim@1", detail="conditional rule")])
    state = s.run(r)
    assert state["dispatch_targets"] == ["Claim@1", "p@1", "q@1", "Claim@1"]
    assert r.tasks[-1]["method"] == "check_rule"
    assert state["status"] == "WAIT_REVIEW" and state["proof_verdict"] is None


@pytest.mark.parametrize("issue", ["truncated", "cycle", "missing", "foreign"])
def test_input_graph_is_checked_before_dispatch(tmp_path, issue):
    seed = graph_spec()
    rows = seed["snapshot"]
    if issue == "truncated":
        rows[0]["truncated"] = ["routes"]
    if issue == "cycle":
        for route in rows[-3:-1]:
            route["needs"] = ["later@1"]
        s = start(tmp_path, **seed)
        assert s.status()["cycle_example"] and not s.status()["available_routes"]
        return
    if issue == "missing":
        rows.pop(3)
    if issue == "foreign":
        rows[3]["ctx"] = "Elsewhere@1"
    with pytest.raises(ValueError):
        start(tmp_path, **seed)


def test_only_one_concurrent_resume_can_dispatch_or_record(tmp_path):
    s = start(tmp_path)
    def resume_and_take(_):
        owner = Session(tmp_path, "trial")
        owner.resume()
        return owner.dispatch()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(resume_and_take, range(2)))
    assert sum(t is not None for t in results) == 1
    binding = s.binding(next(t for t in results if t))
    def submit(_):
        return Session(tmp_path, "trial").observe("one", {"type": "no_progress"}, **binding)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert [state["steps"] for state in pool.map(submit, range(2))] == [1, 1]
    assert len((s.journal.path.parent / "trial.iterations.jsonl").read_text().splitlines()) == 1
    with pytest.raises(ValueError, match="conflict"):
        s.observe("one", {"type": "no_progress"}, **{**binding, "input_digest": "other"})


@pytest.mark.parametrize("cut,steps,pending", [
    ("before_commit", 0, False), ("dispatched", 0, True),
    ("observed", 1, False), ("projecting", 1, False),
])
def test_process_exit_replays_only_committed_actions(tmp_path, cut, steps, pending):
    s = start(tmp_path)
    code = """
import os, sys
from tools.math_loop.session import Session, Replay
s = Session(sys.argv[1], "trial")
s._checkpoint = lambda stage: os._exit(33) if stage == sys.argv[2] else None
s.run(Replay([{"event_id":"one", "reply":{"type":"no_progress"}}]))
"""
    p = subprocess.run([sys.executable, "-B", "-c", code, str(tmp_path), cut],
                       cwd=Path(__file__).resolve().parents[1], env=dict(os.environ), timeout=25)
    assert p.returncode == 33
    view = s.resume()
    assert view["steps"] == steps and bool(view["pending"]) is pending
    if pending:
        assert s.dispatch() is None
        view = s.reconcile("closed", view["pending"]["action_id"], "confirmed no result")
        assert view["steps"] == 1 and view["events"][0]["classification"] == "execution_failure"
    assert s.resume() == view
    assert len((s.journal.path.parent / "trial.iterations.jsonl").read_text().splitlines()) == view["steps"]


def test_stale_wrong_source_and_cancelled_feedback_never_enter_evidence(tmp_path):
    s = start(tmp_path)
    task = s.dispatch()
    payload = dict(type="proof_candidate", target="Claim@1", detail="late draft")
    for i, field in enumerate(["source", "input_digest", "action_id", "context_digest", "goal_digest"]):
        s.observe(f"bad{i}", payload, **{**s.binding(task), field:"wrong"})
    s.observe("wrong", {**payload, "target":"Claim@2"}, **s.binding(task))
    s.cancel("cancel")
    last = s.observe("late", payload, **s.binding(task))
    assert len(last["quarantine"]) == 7 and not last["events"]
    assert last["status"] == "CANCELLED" and not s.dispatch()


def test_corrupt_tail_must_not_reissue_budget(tmp_path):
    s = start(tmp_path)
    s.run(Replay([event(1)]))
    with sqlite3.connect(s.journal.path) as db:
        db.execute("DELETE FROM journal WHERE seq=(SELECT max(seq) FROM journal)")
    with pytest.raises(ValueError, match="corrupt"):
        s.resume()


@pytest.mark.parametrize("bad", ["", None, "not JSON", {}, {"type": "verified"}])
def test_invalid_backend_responses_hit_retry_limit(tmp_path, bad):
    state = start(tmp_path).run(lambda _: bad)
    assert state["steps"] == 2 and state["stop_reason"] == "retry_limit"
    assert state["findings"] == 0 and state["proof_verdict"] is None


def test_unknown_execution_and_unavailable_services_are_distinct(tmp_path):
    def timeout(task):
        raise TimeoutError
    def offline(task):
        raise ConnectionError
    s = start(tmp_path)
    assert s.run(timeout)["stop_reason"] == "unknown_execution"
    assert s.run(offline)["steps"] == 1
    s2 = start(tmp_path, "no-service")
    assert s2.run(offline)["steps"] == 2 and s2.status()["stop_reason"] == "retry_limit"


def test_hard_budgets_and_stop_precedence(tmp_path, monkeypatch):
    s = start(tmp_path, tokens=12)
    assert s.run(lambda task: {"type":"no_progress", "tokens":12})["stop_reason"] == "token_limit"
    assert s.resume()["status"] == "BUDGET"
    with pytest.raises(ValueError):
        start(tmp_path, tokens=500)
    assert start(tmp_path, "unknown", tokens=12).run(lambda _: {"type":"no_progress"})["stop_reason"] == "unmetered"
    s = start(tmp_path, "wall", seconds=2)
    monkeypatch.setattr("tools.math_loop.planner.time.time", lambda: 9e10)
    assert s.dispatch() is None and s.resume()["status"] == "BUDGET"
    assert s.cancel("stop")["stop_reasons"] == ["cancelled", "deadline"]


def test_reference_changed_in_flight_is_quarantined(tmp_path):
    from tools.math_rag import KnowledgeStore
    source = tmp_path / "book.tex"
    source.write_text(r"\begin{lemma}\label{lemma:a}A implies B.\end{lemma}")
    db = tmp_path / ".aris/knowledge/math_kb.sqlite"
    db.parent.mkdir(parents=True)
    with KnowledgeStore(db) as store:
        store.ingest(source, doc_id="N")
        row = store.get("N-LEM-0001")
        store.verify_source(row["reference"], mark_checked=True)
    data = spec()
    data["snapshot"][1]["references"] = [row["reference"]]
    s = start(tmp_path, **data)
    task = s.dispatch()
    hit = task["references"][0]
    assert "A implies B" in hit["excerpt"] and hit["source"]["label"] == "lemma:a"
    assert hit["proof_verdict"] is None and hit["current"]
    source.write_text("changed")
    state = s.observe("late", dict(type="proof_candidate", target=task["target"], detail="draft"),
                      **s.binding(task))
    assert state["quarantine"] and not state["findings"]
    assert not state["references"][0]["current"]


def test_no_blind_redelivery_human_reopens_only_remaining_budget(tmp_path):
    s = start(tmp_path)
    state = s.run(Replay([event(i) for i in range(5)]))
    assert state["status"] == "WAIT_HUMAN"
    s.reopen("human", "prove the contrapositive")
    task = s.dispatch()
    assert task["human_direction"] == "prove the contrapositive"
    state = s.observe("attempt", {"type": "no_progress"}, **s.binding(task))
    assert state["steps"] == 5 and state["stale_count"] == 5 and state["status"] == "WAIT_HUMAN"
    assert not (tmp_path / "prompts").exists()
    w7 = start(tmp_path, "other", w7=True)
    link = tmp_path / "prompts/other/math-loop.json"
    assert json.loads(link.read_text())["handoff"] == w7.status()["handoff"]


def test_expired_reply_cannot_become_finding(tmp_path, monkeypatch):
    s = start(tmp_path, seconds=4)
    task = s.dispatch()
    monkeypatch.setattr("tools.math_loop.planner.time.time", lambda: 9e10)
    state = s.observe("too-late", {"type":"proof_candidate", "target":"Claim@1", "detail":"draft"},
                      **s.binding(task))
    assert state["status"] == "BUDGET" and not state["findings"] and state["quarantine"]


def test_external_action_is_parked_after_real_timeout(tmp_path):
    import time
    s = start(tmp_path)
    report = s.run(lambda _: time.sleep(.25), timeout=.01)
    assert report["stop_reason"] == "unknown_execution"
    assert not s.dispatch()
    assert s.reconcile("timeout", report["events"][0]["action_id"], "worker stopped")["status"] == "RUNNING"


def test_changed_during_dispatch_invalidates_result(tmp_path):
    s = start(tmp_path, **graph_spec())
    task = s.dispatch()
    s.changed("recheck", "common@1")
    state = s.observe("late", dict(type="proof_candidate", target=task["target"], detail="draft"),
                      **s.binding(task))
    assert state["quarantine"] and not state["findings"] and not s.dispatch()


def test_revising_a_premise_creates_a_new_rule_obligation(tmp_path):
    data = graph_spec()
    data["snapshot"] = [r for r in data["snapshot"] if r["id"] != "b@1"]
    owner = start(tmp_path, **data)
    task = owner.dispatch()
    answer = dict(type="counterexample_candidate", target=task["target"], detail="boundary fails",
                  revision_statement="The estimate holds only in the interior")
    result = owner.observe("new", answer, **owner.binding(task))
    assert result["next_route"] != "a@1" and result["blocked_routes"] == ["a@1"]
    snapshot = {obj["id"]:obj for obj in owner.snapshot()}
    assert task["target"] in snapshot["a@1"]["needs"]
    assert task["target"].split("@")[0] + "@2" in snapshot[result["next_route"]]["needs"]
    assert not result["current_reuse"]


def test_stop_does_not_fetch_another_reply(tmp_path):
    s = start(tmp_path)
    backend = Replay([event(1, "proof_candidate", target="Claim@1", detail="draft"), event(2)])
    s.run(backend)
    s.run(backend)
    assert len(backend.replies) == 1 and len(backend.tasks) == 1
    terminal = json.loads((tmp_path / ".aris/runs/trial.json").read_bytes())
    assert terminal["gates"]["math-reuse"]["verdict"] == "BLOCKED"
    assert [ph["status"] for ph in terminal["phases"]] == ["done", "pending"]


def test_simultaneous_hard_stop_keeps_both_reasons(tmp_path):
    s = start(tmp_path, max_steps=1)
    result = s.run(Replay([event("once","proof_candidate",target="Claim@1",detail="draft")]))
    assert result["status"] == "WAIT_REVIEW"
    assert result["stop_reasons"] == ["audit_required","step_limit"]
    assert s.reopen("repair", "tighten estimates")["status"] == "BUDGET"
    assert s.dispatch() is None


@pytest.mark.parametrize("seed", [3, 101, 357])
def test_renamed_reordered_graph_never_transfers_quantifier_order(tmp_path, seed):
    raw = graph_spec()
    randomizer = random.Random(seed)
    names = {r["id"]: f"node_{randomizer.randrange(10**9)}@17" for r in raw["snapshot"]}
    original = json.dumps(raw)
    for k, renamed in names.items():
        original = original.replace('"' + k + '"', '"' + renamed + '"')
    fresh = json.loads(original)
    randomizer.shuffle(fresh["snapshot"])
    goal = next(r for r in fresh["snapshot"] if r["id"] == fresh["goal"])
    goal["quantifiers"] = ["forall x", "exists C"]
    owner = start(tmp_path, **fresh)
    issued = owner.dispatch()
    assert issued["target"] == names["common@1"]
    owner.observe("x", {"target": issued["target"], "type":"route_blocked",
                        "route":issued["route"], "detail":"missing discharge"}, **owner.binding(issued))
    assert start(tmp_path, "exact", **fresh).status()["memory_used"]
    goal["quantifiers"].reverse()
    other = start(tmp_path, "other", **fresh).status()
    assert not other["memory_used"] and other["next_route"] == issued["route"]


def test_paraphrasing_one_source_is_not_a_new_finding(tmp_path):
    s = start(tmp_path)
    replies = [event(i, "observation", target="Claim@1", detail=detail, source_ref="proof.md#estimate")
               for i, detail in enumerate(["x is bounded above by B", "B is an upper bound on x", "x ≤ B"])]
    state = s.run(Replay(replies))
    assert state["steps"] == 3 and state["findings"] == 1 and state["stale_count"] == 2
    assert state["pivot"] == "structural"
