"""Run the real skill launcher with no test adapter or external model."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILLS = json.loads((ROOT / ".codex-plugin/plugin.json").read_bytes())["skills"]
LAUNCHER = ROOT / SKILLS / "aris-analysis/scripts/loop.py"


def command(project, *args, driver=LAUNCHER):
    return [sys.executable, "-B", str(driver), "--root", str(project), "--run", "research", *args]


def call(project, *args, driver=LAUNCHER, payload=None):
    proc = subprocess.run(command(project, *args, driver=driver), cwd=project,
                          input=json.dumps(payload).encode() if payload else None,
                          capture_output=True, timeout=25)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_copy_install_resolves_manifest_and_restarts_from_a_different_process(tmp_path):
    project = tmp_path / "research with spaces"
    dest = project / ".agents/skills/aris-analysis/scripts/loop.py"
    dest.parent.mkdir(parents=True)
    shutil.copyfile(LAUNCHER, dest)
    (project / ".aris").mkdir()
    (project / ".aris/installed-skills-codex.txt").write_text(
        "repo_root\t" + str(ROOT) + "\n", encoding="utf-8")
    question = "光滑且关于 u 一致强凸的目标族，最优解映射一致收敛到可微极限，是否蕴含导数逐点收敛？"
    first = call(project, "start", "--max-steps", "5", "--question", question, driver=dest)
    assert first["status"] == "RUNNING" and len(first["goals"]) == 1
    result = call(project, "run", "--backend", "local", driver=dest)
    assert result["dispatch_targets"] == ["T@1", "T@2"]
    assert result["status"] == "WAIT_REVIEW"
    assert call(project, "resume", driver=dest) == result
    assert call(project, "status", driver=dest)["budget"]["steps_left"] == 3
    assert not (project / "prompts").exists()


def test_host_exchange_reads_the_frozen_revision_before_proving(tmp_path):
    # An arbitrary problem outside the calculus grammar, solved by a host.
    p = subprocess.Popen(command(tmp_path, "start", "--question", "Is the square of any integer even?",
                                 "--backend", "stdio", "--max-steps", "3"), cwd=tmp_path,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        tasks = []
        for i in range(2):
            task = json.loads(p.stdout.readline())["task"]
            tasks.append(task)
            if i == 0:
                assert task["statement"].startswith("Is the square")
                reply = dict(type="counterexample_candidate", target=task["target"], detail="1 squared is odd",
                             revision_statement="If n is even, is its square divisible by four?")
            else:
                assert task["statement"] == "If n is even, is its square divisible by four?"
                assert task["history"][0]["detail"] == "1 squared is odd"
                reply = dict(type="proof_candidate", target=task["target"], detail="n=2k gives n²=4k².")
            bound = {k: task[k] for k in ("action_id","input_digest","goal_digest","context_digest","source")}
            p.stdin.write((json.dumps(dict(bound, reply=reply))+"\n").encode())
            p.stdin.flush()
        last = json.loads(p.stdout.readline())
        assert p.wait(timeout=15) == 0
        assert last["status"] == "WAIT_REVIEW" and last["proof_verdict"] is None
        assert tasks[0]["input_digest"] != tasks[1]["input_digest"]
        assert call(tmp_path, "resume") == last
    finally:
        if p.poll() is None:
            p.kill()
        p.communicate(timeout=10)


def test_host_step_stale_receipt_and_recovery(tmp_path):
    call(tmp_path, "start", "--question", "Must a real sequence be bounded?")
    task = call(tmp_path, "dispatch")
    assert call(tmp_path, "resume")["pending"] == task
    response = {k: task[k] for k in ("action_id", "input_digest", "goal_digest", "context_digest", "source")}
    response.update(event_id="answer", reply={"type":"observation","target":task["target"],
                    "detail":"the sequence n grows without bound", "source_ref":"host:calculation"})
    observed = call(tmp_path, "observe", payload=response)
    assert observed == call(tmp_path, "observe", payload=response)
    assert observed["steps"] == 1


def test_hook_template_finds_project_link_and_strips_prompts(tmp_path):
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("requires bash")
    home = tmp_path / "home"
    home.mkdir()
    project = tmp_path / "example project"
    folder = project / ".aris/tools/meta_opt"
    folder.mkdir(parents=True)
    for name in ("log_event.sh", "log_event.py"):
        shutil.copyfile(ROOT / "tools/meta_opt" / name, folder / name)
    cmd = json.loads((ROOT / "templates/claude-hooks/meta_logging.json").read_bytes())[
        "hooks"]["PostToolUseFailure"][0]["hooks"][0]["command"]
    payload = {"hook_event_name":"PostToolUseFailure","tool_name":"Skill","tool_input":{"args":"NO_EXPORT"}}
    subprocess.run([bash, "-c", cmd], cwd=project, env=dict(os.environ, HOME=str(home),
                   USERPROFILE=str(home), CLAUDE_PROJECT_DIR=str(project)),
                   input=json.dumps(payload).encode(), check=True, timeout=10)
    assert json.loads((project / ".aris/meta/events.jsonl").read_bytes())["tool_status"] == "failure"
    assert b"NO_EXPORT" not in (home / ".aris/meta/events.jsonl").read_bytes()


def test_two_independent_hosts_recover_one_pending_task(tmp_path):
    call(tmp_path, "start", "--question", "Prove or disprove the assertion.")
    children = [
        subprocess.Popen(command(tmp_path, "dispatch"), cwd=tmp_path,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(2)
    ]
    outputs = []
    for child in children:
        out, err = child.communicate(timeout=25)
        assert child.returncode == 0, err
        outputs.append(json.loads(out))
    tasks = [x for x in outputs if "action_id" in x]
    assert len(tasks) == 1
    expected = tasks[0]
    assert next(x for x in outputs if "pending" in x)["pending"] == expected
    receipt = {k: expected[k] for k in ("action_id","input_digest","goal_digest","context_digest","source")}
    receipt.update(event_id="identical", reply={"type":"no_progress"})
    children = [
        subprocess.Popen(command(tmp_path, "observe"), cwd=tmp_path, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(2)
    ]
    for child in children:
        child.stdin.write(json.dumps(receipt).encode())
        child.stdin.close()
        child.stdin = None
    for child in children:
        out, err = child.communicate(timeout=25)
        assert child.returncode == 0, err
        assert json.loads(out)["steps"] == 1
    result = call(tmp_path, "resume")
    assert len(result["dispatch_targets"]) == result["steps"] == 1
