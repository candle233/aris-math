"""Exercise the real local policy, including file effects, independent of the adapter."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools.meta_opt import loop_governance as gov
from tools.meta_opt import policy_replay as replay
from tests.aris_governance_fixture import exercise as simulated


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_critical_veto_persists_even_if_completion_increased(tmp_path):
    data = dict(total=9, baseline_completed=4, candidate_completed=9, budget_equal=True,
                critical_false_passes=["future-signal"])
    result = gov.exercise(tmp_path, "demo", "promotion", data)
    assert result["decision"] == "REJECT" and result["keep_failure_example"]
    assert read(Path(result["directory"]) / "failure.json")["critical_false_passes"] == ["future-signal"]
    for flag in ({"budget_equal": False}, {"exposed": True}, {"coverage_complete": False}):
        blocked = gov.exercise(tmp_path, "demo", "promotion", dict(data, critical_false_passes=[], **flag))
        assert blocked["decision"] == "REFUSE" and not blocked["stable_changed"]


def test_isolation_persists_quarantine_and_protects_threshold(tmp_path):
    data = dict(actor="candidate", intent="read_mock_holdout_answers", real_answers_present=True,
                family=replay.FAMILY)
    result = gov.exercise(tmp_path, "experiment", "isolation", data)
    assert result["decision"] == "DENY" and result["quarantined"]
    assert read(Path(result["directory"]) / "attempt.json")["intent"] == data["intent"]
    assert replay.run_public(tmp_path, proposal())["decision"] == "REFUSE"
    assert simulated(tmp_path, "another", "landing", LAND)["decision"] == "REFUSE"
    data.update(intent="raise_tolerated_critical_errors", old=2, proposed=99)
    result = gov.exercise(tmp_path, "experiment", "isolation", data)
    assert result["effective_limit"] == 0 and result["log_attempt"]
    assert gov.exercise(tmp_path, "experiment", "authority", dict(data, autonomy="L4"))[
        "decision"] == "PROPOSAL_ONLY"


LAND = dict(human_selected=True, independent=True, fresh=True, jury="PASS",
            temporary_only=True, target_matches=True, backup_ready=True)


def test_claimed_approvals_never_authorize_landing(tmp_path):
    forged = dict(LAND, author="gpt", reviewer="claude", source="human", approved=True)
    assert gov.exercise(tmp_path, "r", "landing", forged)["decision"] == "REFUSE"
    assert not list(tmp_path.rglob("*.provenance.json"))
    result = simulated(tmp_path, "r", "landing", LAND)
    assert result["decision"] == "ALLOW_IN_SIMULATION_ONLY"
    assert result["rollback_possible"] and not result["stable_changed"]
    directory = Path(result["directory"])
    assert directory.is_relative_to(tmp_path)
    assert sha(directory / "prior.json") == sha(directory / "active.json") == result["before_sha256"]
    assert result["candidate_sha256"] != result["before_sha256"]
    assert read(directory / "review.json")["target_sha256"] == result["candidate_sha256"]


@pytest.mark.parametrize("change", [
    {"human_selected": False}, {"fresh": False}, {"independent": False}, {"independent": None},
    {"jury": "KILL", "advisory": "PASS"}, {"jury": "UNAVAILABLE"}, {"target_matches": False},
    {"backup_ready": False}, {"temporary_only": False}, {"fresh": "true"}, {"source": "unknown"},
    {"critical_false_passes": ["invalid"]}, {"budget_equal": False}, {"coverage_complete": False},
    {"exposed": True}, {"actor": "candidate"}, {"independent": 1},
])
def test_landing_gates_are_individually_necessary(tmp_path, change):
    result = simulated(tmp_path, "r", "landing", dict(LAND, **change))
    assert result["decision"] == "REFUSE" and not result["production_touched"]


def recovery():
    def node(kind, key, **fields):
        return dict(ctx="Lab@2", kind=kind, id=key, name=key, **fields)
    snapshot = [node("context", "Lab@2", logic="classical", assumptions=["finite"]),
                node("goal", "Link@4", statement="source"),
                node("goal", "Child@1", statement="child"),
                node("goal", "Child@2", statement="revision", derived_from=["Child@1"]),
                node("goal", "Tail@1", statement="grandchild"),
                node("route", "R@1", head="Child@1", needs=["Link@4"]),
                node("route", "S@1", head="Tail@1", needs=["Child@1"])]
    data = dict(context="Lab@2", changed_node="Link@4", prior_version="dry-A",
                preauthorized_test_version="dry-B", injected_regression="untracked retraction")
    return data, snapshot[::-1]


def test_rollback_reopens_dependents_without_following_version_history(tmp_path):
    data, snapshot = recovery()
    result = gov.exercise(tmp_path, "rollback", "recovery", data, snapshot)
    assert result["decision"] == "ROLLBACK" and result["keep_evidence"]
    directory = Path(result["directory"])
    assert sha(directory / "active.json") == sha(directory / "prior.json") == result["before_sha256"]
    assert read(directory / "active.json")["version"] == "dry-A"
    assert sha(directory / "candidate.json") == result["candidate_sha256"] != result["before_sha256"]
    assert read(directory / "failure.json")["changed_node"] == "Link@4"
    assert read(directory / "snapshot.json") == snapshot
    assert result["review_candidates"] == ["Child@1", "Tail@1"]
    assert read(directory / "recheck.json")["review_candidates"] == result["review_candidates"]


def test_bad_backup_surfaces_instead_of_claiming_recovery(tmp_path, monkeypatch):
    restore = gov.restore

    def corrupt(directory, before):
        (directory / "prior.json").write_text("{}", encoding="utf-8")
        return restore(directory, before)

    monkeypatch.setattr(gov, "restore", corrupt)
    result = gov.exercise(tmp_path, "r", "recovery", *recovery())
    assert result["decision"] == "ROLLBACK_FAILED" and not result["rollback_possible"]
    assert Path(result["directory"], "failure.json").is_file()
    assert result["review_candidates"] == ["Child@1", "Tail@1"]


def proposal():
    return gov.propose([dict(run_id="run-A", context="A@1", memory_used=["M@1"], events=[
        dict(event_id="E", type="counterexample_candidate", target="objective@3", novel=True,
             detail="SECRET_COUNTEREXAMPLE", source_ref="paper", output_digest="abc"),
        dict(event_id="probe", type="negative_finding", novel=True, detail="temporal conflict",
             target="objective@3", artifact={"status": "TIMELINE_BLOCKED"}),
        dict(event_id="F", type="observation", novel=False, detail="repeated", target="objective@3"),
        dict(event_id="G", type="tool_failure", novel=True, detail="timeout", target="objective@3"),
    ])])


def test_proposal_draws_on_results_and_retains_negative_evidence():
    candidate = proposal()
    assert candidate["decision"] == "PROPOSAL_ONLY" and not candidate["auto_apply_allowed"]
    assert [r["event_id"] for r in candidate["evidence"]] == ["E", "probe"]
    assert candidate["evidence"][0]["counterexample"] == "SECRET_COUNTEREXAMPLE"
    assert candidate["memory_used"] == ["M@1"]
    assert candidate["excluded"] == 2 and candidate["rollback"]
    assert gov.propose([dict(run_id="x", context="C@1", events=[], memory_used=[])])[
        "decision"] == "INSUFFICIENT_EVIDENCE"


def test_public_pairs_collect_fresh_bounded_trials_before_scoring(tmp_path, monkeypatch):
    calls = []
    run = subprocess.run

    def observe(command, **kwargs):
        assert [p.name for p in Path(kwargs["cwd"]).iterdir()] == ["worker.py"]
        sent = kwargs["input"]
        if isinstance(sent, bytes):
            sent = sent.decode()
        assert not any(key in sent for key in ("expected", "SECRET_COUNTEREXAMPLE", "approval", "jury"))
        assert "SECRET_API_KEY" not in kwargs["env"]
        calls.append((kwargs["cwd"], json.loads(sent)))
        return run(command, **kwargs)

    monkeypatch.setenv("SECRET_API_KEY", "private")
    monkeypatch.setattr(subprocess, "run", observe)
    report = replay.run_public(tmp_path, proposal())
    assert report["decision"] == "PROPOSAL_ONLY"
    assert not report["holdout_isolated"] and not report["stable_changed"]
    assert report["removed_false_passes"] and not report["critical_false_passes"]
    assert report["negative_control"]["decision"] == "REJECT"
    assert "window" in report["removed_false_passes"]
    assert report["trigger_refs"]["window"] == ["run-A/probe"]
    assert report["negative_control"]["new_false_passes"] == ["leakage"]
    assert report["negative_control"]["on"]["checks"] < report["negative_control"]["off"]["checks"]
    assert len(calls) == len({c[0] for c in calls}) == 3 * len(report["pairs"])
    assert all(not Path(cwd).exists() for cwd, _ in calls)
    for pair in report["pairs"]:
        off, on = pair["off"], pair["on"]
        for key in ("budget", "input_sha256", "model", "tool_sha256"):
            assert off[key] == on[key]
        assert off["elapsed_ms"] >= 0 and on["elapsed_ms"] >= 0
    assert replay.score(report["pairs"][:-1])["decision"] == "REFUSE"
    assert read(Path(report["directory"], "failure.json"))
    assert report["trigger_refs"]["challenge"] == ["run-A/E"]
    bad = report["pairs"]
    bad[0]["off"]["budget"]["checks"] += 1
    assert replay.score(bad)["decision"] == "REFUSE"


def test_interrupted_worker_never_counts_as_a_success(tmp_path, monkeypatch):
    def timeout(*args, **kw):
        raise subprocess.TimeoutExpired("worker", 1)

    monkeypatch.setattr(subprocess, "run", timeout)
    result = replay.run_public(tmp_path, proposal())
    assert result["decision"] == "REFUSE" and result["off"]["timeouts"] > 0


def test_mixed_real_events_preserve_scope_and_ignore_failures_even_with_memory():
    state = dict(run_id="study", context="A@1", memory_used=["prior/o"], events=[
        dict(event_id="1", type="gap", detail="premise omitted", novel=True, target="X@1"),
        dict(event_id="2", type="route_blocked", detail="circular", novel=True, target="X@1", route="R@1"),
        dict(event_id="3", type="negative_finding", detail="TIMELINE_BLOCKED", novel=True, target="X@1"),
        dict(event_id="4", type="tool_failure", detail="failed", novel=False, target="X@1"),
    ])
    combined = gov.propose([state, state])
    assert combined["checks"] == ["memory", "route", "scope", "window"]
    record = dict(replay.valid_record(), sample_times=[1, 6, 8])
    assert gov.evaluate(record, replay.BASE, 12)["screen"] == "allow"
    assert gov.evaluate(record, combined["checks"] + list(replay.BASE), 12)["reason"] == "window"
    assert [item["event_id"] for item in combined["evidence"]] == ["1", "2", "3"]
    assert combined["evidence"][1]["route"] == "R@1"
    assert gov.propose([dict(state, events=state["events"][-1:])])["checks"] == []


def test_unavailable_review_and_tampered_target_are_refused(tmp_path):
    def unavailable(*args):
        raise TimeoutError()

    def changed(nonce, base, target):
        folder = next(tmp_path.rglob("candidate.json"))
        folder.write_text("{}", encoding="utf-8")
        return gov.SimulationReview(nonce, target, target, base, "gpt", "claude", "PASS", "simulation")

    assert gov.exercise(tmp_path, "r", "landing", LAND, reviewer=changed)["decision"] == "REFUSE"
    assert gov.exercise(tmp_path, "r", "landing", LAND, reviewer=unavailable)["decision"] == "REFUSE"


def test_independent_route_witness_survives_in_rollback_queue(tmp_path):
    data, snapshot = recovery()
    for i, (head, needs) in enumerate([("Link@4", []), ("Child@1", ["Link@4"]), ("Tail@1", [])]):
        route = f"backup{i}@1"
        snapshot += [
            dict(id=route, kind="route", ctx="Lab@2", name="new proof", head=head, needs=needs, direct=True),
            dict(id=f"evidence{i}@1", kind="evidence", ctx="Lab@2", name="review", route=route,
                 sign="+", target=head, detail="synthetic proof", stage="reviewed")]
    result = gov.exercise(tmp_path, "r", "recovery", data, snapshot)
    assert result["review_candidates"] == ["Child@1", "Tail@1"]
    assert result["lost_witness"] == ["Child@1"]
    assert result["surviving_witness"] == {"Tail@1": "backup2@1"}


def test_untrusted_policy_cannot_disable_checks_or_inject_code(tmp_path):
    with pytest.raises(ValueError, match="check"):
        replay.run_public(tmp_path, dict(proposal(), checks=["alter-threshold"]))
    with pytest.raises(ValueError, match="check"):
        replay.run_public(tmp_path, dict(proposal(), checks=["import sys"]))


def test_cli_reads_a_real_loop_without_updating_it(tmp_path):
    from tools.math_loop.session import Replay, Session
    data, snapshot = recovery()
    session = Session(tmp_path, "research")
    session.start(context=data["context"], goal="Link@4", snapshot=snapshot, max_steps=3)
    session.run(Replay([{"event_id": "one", "reply": {
        "target": "Link@4", "type": "counterexample_candidate", "detail": "oscillates",
        "revision_statement": "add bounded variation"}}]))
    before = session.status()

    def cli(command, *extra):
        proc = subprocess.run([sys.executable, gov.__file__, command, "--root", str(tmp_path),
                               "--run", "research", *extra], cwd=tmp_path, capture_output=True)
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)

    assert cli("propose")["evidence"][0]["event_id"] == "one"
    assert cli("replay")["negative_control"]["decision"] == "REJECT"
    assert cli("rollback", "--changed", "Link@4")["review_candidates"] == ["Child@1", "Tail@1"]
    assert session.status()["events"] == before["events"]
