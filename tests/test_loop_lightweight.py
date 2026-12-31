"""Cost invariants and reliability of the compact math dispatch path."""
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tools.math_loop import planner
from tools.math_loop.journal import encode
from tools.math_loop.session import Session


def study(root, name="study", **options):
    s = Session(root, name)
    s.start("X@1", "G@1", [
        dict(id="X@1", ctx="X@1", kind="context", name="analysis",
             logic="classical", assumptions=["compact interval"]),
        dict(id="G@1", ctx="X@1", kind="goal", name="goal", statement="Estimate the error.")
    ], max_steps=70, **options)
    return s


def observation(task):
    step = task["attempt"]
    return dict(type="observation", target=task["target"], detail=f"sample {step} " + "估计误差" * 100,
                source_ref=f"proof#{step}")


def test_bounded_dispatch_no_duplicate_evidence_storage(tmp_path):
    s = study(tmp_path)
    tasks = []

    def work(task):
        tasks.append(task)
        return observation(task)

    state = s.run(work, limit=40)
    assert state["steps"] == state["findings"] == 40
    assert len(state["events"]) == len(state["history"]) == 40
    assert len(encode(tasks[39]).encode()) <= len(encode(tasks[9]).encode()) + 200
    assert tasks[-1]["history"][-1]["source_ref"] == "proof#39"
    assert tasks[-1]["history_omitted"] > 0
    with s.journal.transaction() as db:
        bodies = [body for (body,) in db.execute("SELECT body FROM journal")]
    assert sum(b.count("sample 1 ") for b in bodies) == 1
    assert s.event("1")["reply"]["source_ref"] == "proof#1"
    assert Session(tmp_path, "study").resume() == state


def test_active_run_materializes_full_files_only_on_request_or_pause(tmp_path):
    s = study(tmp_path)
    s.run(observation, limit=4)
    assert not (s.folder / "handoff.json").exists()
    assert not (s.folder / "status.md").exists()
    current = s.export()
    assert len(json.loads(Path(current["handoff"]).read_bytes())["history"]) == 4
    assert s.cancel("stop")["status"] == "CANCELLED"
    assert json.loads(Path(current["handoff"]).read_bytes())["status"] == "CANCELLED"


def test_steady_state_does_not_reduce_old_observations_again(tmp_path, monkeypatch):
    applied = []
    original = planner.apply_observation

    def count(state, entry):
        applied.append(entry["event_id"])
        return original(state, entry)

    monkeypatch.setattr(planner, "apply_observation", count)
    s = study(tmp_path)
    s.run(observation, limit=10)
    s.run(observation, limit=5)
    assert len(applied) == len(set(applied)) == 15
    # A cold read validates the complete committed prefix.
    assert Session(tmp_path, "study").status()["findings"] == 15
    assert len(applied) == 30


def test_external_rewrite_with_same_head_is_never_accepted(tmp_path):
    s = study(tmp_path)
    s.run(observation, limit=4)
    with sqlite3.connect(s.journal.path) as db:
        db.execute("UPDATE journal SET body=replace(body,'sample 1 ','sample X ') WHERE seq=3")
    with pytest.raises(ValueError, match="corrupt"):
        s.dispatch()
    with pytest.raises(ValueError, match="corrupt"):
        Session(tmp_path, "study").resume()


def test_escaping_references_cannot_modify_a_cache_or_pending_task(tmp_path):
    s = study(tmp_path)
    before = s.run(observation, limit=2)
    before["history"][0]["detail"] = "bad"
    before["events"].clear()
    task = s.dispatch()
    task["context"]["name"] = "edited"
    task["history"][-1]["detail"] = "edited"
    fresh = Session(tmp_path, "study").status()
    assert fresh == s.status()
    assert fresh["pending"]["context"]["name"] == "analysis"
    assert fresh["steps"] == 2


def test_hot_runner_sees_cancellation_by_another_owner(tmp_path):
    s = study(tmp_path)

    def cancel(task):
        Session(tmp_path, "study").cancel("external")
        return observation(task)

    state = s.run(cancel)
    assert state["status"] == "CANCELLED" and len(state["quarantine"]) == 1
    assert state["steps"] == 0


def test_large_receipt_available_via_cli_and_snapshot_does_not_duplicate_payload(tmp_path):
    root = Path(__file__).resolve().parents[1]
    command = [sys.executable, "-B", str(root / "tools/aris_math.py"),
               "--root", str(tmp_path), "--run", "study"]
    s = study(tmp_path)
    data = "long mathematical argument " * 800
    s.run(lambda task: dict(observation(task), detail=data), limit=1)
    task = s.dispatch()
    ref = task["history"][0]
    assert ref["truncated"] and "detail" not in ref
    event = json.loads(subprocess.check_output([*command, "event", str(ref["step"])]))
    assert event["reply"]["detail"] == data
    assert event["event"]["output_digest"] == ref["output_digest"]
    brief = json.loads(subprocess.check_output([*command, "--brief", "status"]))
    assert "events" not in brief and "history" not in brief and brief["last"]["truncated"]
    assert brief["pending"] == task
    before = s.journal.path.read_bytes()
    subprocess.check_output([*command, "--brief", "export"])
    assert (s.folder / "handoff.json").read_text(encoding="utf-8").count(data) == 1
    assert s.journal.path.read_bytes() == before


def test_stale_or_corrupt_external_event_cannot_hide_behind_cache(tmp_path):
    owner = study(tmp_path)
    owner.run(observation, limit=2)

    def corrupt(task):
        with sqlite3.connect(owner.journal.path) as db:
            db.execute("UPDATE journal SET body='{}' WHERE seq=3")
        return observation(task)

    with pytest.raises(ValueError, match="corrupt"):
        owner.run(corrupt, limit=1)


def test_recall_skips_unrelated_context_but_reuses_scoped_failures(tmp_path, monkeypatch):
    study(tmp_path, "prior").run(observation, limit=1)
    Session(tmp_path, "other").start("Y@1", "G@1", [
        dict(id="Y@1", ctx="Y@1", kind="context", name="other", logic="classical", assumptions=["Y"]),
        dict(id="G@1", ctx="Y@1", kind="goal", name="goal", statement="Estimate the error.")])
    reader = Session(tmp_path, "fresh")
    loaded = []
    read = reader.journal.read

    def trace(db, run):
        loaded.append(run)
        return read(db, run)

    monkeypatch.setattr(reader.journal, "read", trace)
    reader.start("X@1", "G@1", [
        dict(id="X@1", ctx="X@1", kind="context", name="analysis",
             logic="classical", assumptions=["compact interval"]),
        dict(id="G@1", ctx="X@1", kind="goal", name="goal", statement="Estimate the error.")])
    assert loaded == ["prior"] and len(reader.status()["memory_used"]) == 1


def test_pending_legacy_dispatch_can_be_completed_without_rewriting_history(tmp_path):
    s = study(tmp_path)
    task = s.dispatch()
    # Recreate the older uncompressed journal representation and its checksum.
    from tools.math_loop.journal import digest
    with s.journal.transaction(write=True) as db:
        prev = db.execute("SELECT checksum FROM journal WHERE seq=1").fetchone()[0]
        eid, body = db.execute("SELECT eid,body FROM journal WHERE seq=2").fetchone()
        legacy = encode(dict(json.loads(body), task=task))
        checksum = digest([prev, "study", 2, eid, legacy])
        db.execute("UPDATE journal SET body=?,checksum=? WHERE seq=2", (legacy, checksum))
        db.execute("UPDATE heads SET checksum=?", (checksum,))
    cold = Session(tmp_path, "study")
    assert cold.resume()["pending"] == task
    assert cold.observe("accepted-once", observation(task), **cold.binding(task))["steps"] == 1
    with cold.journal.transaction() as db:
        assert db.execute("SELECT body FROM journal WHERE seq=2").fetchone()[0] == legacy


def test_changed_local_step_digest_cannot_substitute_for_a_calculation(tmp_path):
    from tools.math_loop import calculus
    s = Session(tmp_path, "calculate")
    s.start(**calculus.specification(
        "光滑且关于 u 一致强凸的目标族，最优解映射一致收敛到可微极限，是否蕴含导数逐点收敛？"))
    s.run(calculus.solve, limit=1)
    task = s.dispatch("local-calculus")
    assert "detail" not in task["history"][0]
    assert calculus.solve(task)["type"] == "proof_candidate"
    task["history"][0]["recorded_digest"] = "0" * 64
    assert calculus.solve(task)["type"] == "no_progress"


def test_candidate_stream_cannot_reintroduce_full_history(tmp_path):
    s = study(tmp_path)

    def challenge(task):
        return dict(observation(task), type="counterexample_candidate")
    s.run(challenge, limit=20)
    task = s.dispatch()
    assert len(task["history"]) == 1 and len(task["evidence"]) <= 2
    assert task["evidence_omitted"] + len(task["evidence"]) == 19
    assert len(s.status()["visible_evidence"]) == 20
    assert s.event(2)["reply"]["type"] == "counterexample_candidate"
    assert Session(tmp_path, "study").status()["pending"] == task
