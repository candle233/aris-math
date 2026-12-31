"""Ingest real offline program results without vendoring the optional fixtures."""
from collections import Counter
import json
import os
from pathlib import Path

import pytest

from tools.math_loop.observations import classify, Probe
from tools.math_loop.session import Session


@pytest.mark.parametrize("rc,body", [
    (-1, "{}"), (9, "{}"), (True, "{}"), (0, "{"), (1, '{"status":"INFEASIBLE"}'),
    (2, '{"status":"INPUT_ERROR"}'), (0, '{"status":"INPUT_ERROR","reason":"bad"}'),
    (0, '{"status":"FEASIBLE","proof_verdict":"accepted"}'),
])
def test_malformed_results_are_not_discoveries(rc, body):
    assert classify(rc, body)["classification"] == "execution_failure"


def test_real_command_failure_and_input_error(tmp_path):
    script, data = tmp_path / "checker.py", tmp_path / "data.json"
    data.write_text('{"context":"C@1","goal":"G@1"}')
    script.write_text("import sys\nsys.exit(3)\n")
    task = {"context": {"id": "C@1"}, "target": "G@1"}
    assert Probe(script, "check", data)(task)["type"] == "tool_failure"
    script.write_text('print(\'{"status":"INPUT_ERROR","reason":"bad shape","proof_verdict":null}\')\nraise SystemExit(2)\n')
    assert Probe(script, "check", data)(task)["type"] == "input_invalid"


def test_external_processes_if_supplied(tmp_path):
    if "ARIS_LOOP_KIT" not in os.environ:
        pytest.skip("optional external reference programs are outside the repository")
    kit = Path(os.environ["ARIS_LOOP_KIT"])
    ref = kit / "reference"
    summary = Counter()
    observations = []
    for i, line in enumerate((kit / "cases/domain.jsonl").read_text(encoding="utf-8").splitlines()):
        script, action, data = json.loads(line)["args"]
        problem = json.loads((ref / data).read_text(encoding="utf-8"))
        ctx, target = problem["context"], problem["goal"]
        project = tmp_path / str(i)
        session = Session(project, "check")
        session.start(ctx, target, [
            dict(id=ctx, ctx=ctx, kind="context", name="model", assumptions=[json.dumps(problem)], logic="classical"),
            dict(id=target, ctx=ctx, kind="goal", name=action, statement=action)], max_steps=1)
        session.run(Probe(ref / script, action, ref / data))
        state = Session(project, "check").resume()
        assert state["steps"] == 1 and state["proof_verdict"] is None
        row = state["history"][0]["artifact"]
        assert row["proof_verdict"] is None
        assert row["classification"] == state["events"][0]["classification"]
        summary[row["classification"]] += 1
        observations.append((action, row["status"], row["returncode"], row["classification"]))
    print(json.dumps(observations))
    assert summary == {"check_completed": 6, "negative_finding": 6, "input_invalid": 2}
    assert {"FEASIBLE", "INFEASIBLE", "EQUILIBRIUM_MISMATCH", "TIMELINE_BLOCKED", "KKT_MISMATCH",
            "ZERO_GAP", "POSITIVE_GAP", "NONDIFFERENTIABLE"} <= {row[1] for row in observations}
