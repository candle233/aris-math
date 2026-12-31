"""Optional knowledge workflows share the installers' existing ownership lifecycle."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILLS = {"knowledge-ingest", "knowledge-search", "knowledge-verify"}


def installer(project, platform, shell, *flags, ok=True):
    args = ["--platform", platform, "--no-doc", *flags]
    if "--dry-run" not in flags:
        args.append("--quiet")
    if shell == "pwsh":
        exe = shutil.which("pwsh") or shutil.which("powershell")
        if os.name != "nt" or not exe:
            pytest.skip("requires Windows junctions")
        args = ["-" + x[2:].replace("-", "") if x.startswith("--") else x for x in args]
        command = [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                   str(ROOT / "tools/install_aris.ps1"), str(project)]
    else:
        if not shutil.which("bash"):
            pytest.skip("requires bash")
        command = ["bash", (ROOT / "tools/install_aris.sh").as_posix(), project.as_posix()]
    home = project.parent / "home"
    home.mkdir(exist_ok=True)
    p = subprocess.run([*command, *args], cwd=ROOT, capture_output=True, timeout=150,
                       encoding="utf-8", errors="replace", env=dict(os.environ,
                       HOME=str(home), USERPROFILE=str(home), MSYS="winsymlinks:nativestrict"))
    assert (p.returncode == 0) == ok, p.stdout + p.stderr
    return p.stdout + p.stderr


def config(project, platform):
    if platform == "claude":
        return json.loads((project / ".mcp.json").read_bytes())["mcpServers"]
    from tools.install_knowledge import as_toml
    return as_toml((project / ".codex/config.toml").read_text(encoding="utf-8"))["mcp_servers"]


def check_server(project, entry):
    assert Path(entry["env"]["MATH_RAG_DB"]) == project / ".aris/knowledge/math_kb.sqlite"
    doc = project / "note.tex"
    doc.write_text(r"\begin{lemma}\label{lem:limit}Uniform convergence implies pointwise convergence.\end{lemma}")
    requests = [("initialize", {"protocolVersion":"2024-11-05", "capabilities":{},
                                "clientInfo":{"name":"local-test","version":"1"}}),
                ("tools/list", {}),
                ("tools/call", {"name":"kb_ingest", "arguments":{"path":str(doc), "doc_id":"EX"}}),
                ("tools/call", {"name":"kb_search", "arguments":{"query":"uniform convergence"}})]
    lines = [json.dumps(dict(jsonrpc="2.0", id=i, method=m, params=body))
             for i,(m,body) in enumerate(requests, 1)]
    lines.insert(1, '{"jsonrpc":"2.0","method":"notifications/initialized"}')
    p = subprocess.run([entry["command"], *entry["args"]], input=("\n".join(lines)+"\n").encode(),
                       cwd=project.parent, env=dict(os.environ, **entry["env"]), capture_output=True,
                       check=True, timeout=25)
    messages = {r["id"]:r["result"] for r in map(json.loads, p.stdout.splitlines())}
    assert len(messages[2]["tools"]) == 9
    assert not messages[3].get("isError") and not messages[4].get("isError")
    hit = json.loads(messages[4]["content"][0]["text"])["hits"][0]
    assert hit["reference"].startswith("EX@1/") and hit["proof_verdict"] is None


@pytest.mark.parametrize("shell", ["bash", "pwsh"])
@pytest.mark.parametrize("platform", ["codex", "claude"])
def test_opt_in_reconcile_remove(tmp_path, platform, shell):
    project = tmp_path / "math project"
    project.mkdir()
    skills = project / (".agents" if platform == "codex" else ".claude") / "skills"
    cfg = project / (".codex/config.toml" if platform == "codex" else ".mcp.json")
    flags = ("--skills", "aris-analysis")
    plan = installer(project, platform, shell, *flags, "--with-knowledge", "--dry-run")
    assert "math-rag" in plan and not cfg.exists() and not skills.exists()
    installer(project, platform, shell, *flags, "--with-knowledge")
    assert {f.name for f in skills.glob("knowledge-*")} == SKILLS
    assert (skills / "aris-analysis/SKILL.md").is_file()
    for name in SKILLS:
        assert (skills / name / "SKILL.md").resolve() == (ROOT / "plugins/aris-knowledge/skills" / name / "SKILL.md").resolve()
    before = cfg.read_bytes()
    check_server(project, config(project, platform)["math-rag"])
    db = project / ".aris/knowledge/math_kb.sqlite"
    data = db.read_bytes()
    installer(project, platform, shell, "--reconcile", "--skip-new")
    assert cfg.read_bytes() == before and all((skills / name).exists() for name in SKILLS)
    installer(project, platform, shell, "--uninstall")
    assert not cfg.exists() and all(not os.path.lexists(skills / name) for name in SKILLS)
    assert db.read_bytes() == data


def test_analysis_route_and_store_guides():
    for mirror in ("skills", "skills/skills-codex"):
        text = (ROOT / mirror / "aris-analysis/SKILL.md").read_text(encoding="utf-8")
        assert all(name in text for name in ("/proof-writer", "/proof-checker", "/lean-formalize", "/lean4"))
    ref = (ROOT / "plugins/aris-knowledge/references/schema-and-separation.md").read_text(encoding="utf-8")
    assert all(name in ref for name in ("math_kb.sqlite", "research-wiki/graph/claims.jsonl", "math-loop.sqlite3"))
    assert "demo.sqlite" not in ref and ".aris/wiki/" not in ref


@pytest.mark.parametrize("platform", ["codex", "claude"])
def test_conflict_or_edited_registration_is_not_owned(tmp_path, platform):
    from tools.install_knowledge import plan
    codex = platform == "codex"
    config_path = tmp_path / (".codex/config.toml" if codex else ".mcp.json")
    manifest = tmp_path / ".aris" / ("installed-skills-codex.txt" if codex else "installed-skills.txt")
    manifest.parent.mkdir()
    config_path.parent.mkdir(exist_ok=True)
    foreign = ('[mcp_servers.math-rag]\ncommand="custom"\n' if codex else
               '{"mcpServers":{"math-rag":{"command":"custom"}}}')
    config_path.write_text(foreign, encoding="utf-8")
    original = config_path.read_bytes()
    with pytest.raises(ValueError, match="refusing to overwrite"):
        plan(tmp_path, platform, "on")
    assert config_path.read_bytes() == original
    other = ('# Keep me\n[mcp_servers.other]\ncommand="other"\n' if codex else
             '{"otherSetting":true,"mcpServers":{"other":{"command":"other"}}}')
    config_path.write_text(other, encoding="utf-8")
    marker = plan(tmp_path, platform, "on").split()[0]
    plan(tmp_path, platform, "on", marker)
    manifest.write_text(f"knowledge_mcp\t{marker}\n", encoding="utf-8")
    assert config(tmp_path, platform)["other"] == {"command": "other"}
    assert not list(tmp_path.rglob("*.sqlite"))
    if codex:
        assert config_path.read_bytes().startswith(b"# Keep me")
    else:
        assert json.loads(config_path.read_bytes())["otherSetting"]
    edited = config_path.read_bytes().replace(b"server.py", b"custom.py")
    config_path.write_bytes(edited)
    with pytest.raises(ValueError, match="refusing to overwrite"):
        plan(tmp_path, platform, "on")
    plan(tmp_path, platform, "off", "off")
    assert config_path.read_bytes() == edited


@pytest.mark.parametrize("platform", ["codex", "claude"])
def test_opt_out_removes_only_the_plugin(tmp_path, platform):
    p = tmp_path / "local project"
    p.mkdir()
    codex = platform == "codex"
    skills = p / (".agents" if codex else ".claude") / "skills"
    cfg = p / (".codex/config.toml" if codex else ".mcp.json")
    shell = "pwsh" if os.name == "nt" else "bash"
    installer(p, platform, shell, "--skills", "aris-analysis")
    assert not cfg.exists() and not list(skills.glob("knowledge-*"))
    cfg.parent.mkdir(exist_ok=True)
    initial = ('# original\n[mcp_servers.other]\ncommand="other"\n' if codex
               else '{"mcpServers":{"other":{"command":"other"}},"unrelated":1}')
    cfg.write_text(initial, encoding="utf-8")
    original = cfg.read_bytes()
    installer(p, platform, shell, "--reconcile", "--with-knowledge", "--skip-new")
    assert set(config(p, platform)) == {"other", "math-rag"}
    installer(p, platform, shell, "--reconcile", "--without-knowledge", "--skip-new")
    assert (skills / "aris-analysis/SKILL.md").is_file() and not list(skills.glob("knowledge-*"))
    assert config(p, platform) == {"other":{"command":"other"}}
    if codex:
        assert cfg.read_bytes() == original
    else:
        assert json.loads(cfg.read_bytes()) == json.loads(original)


def test_snapshot_pipes_into_routes_and_keeps_array_default(tmp_path):
    cmd = [sys.executable, "-B", str(ROOT / "tools/aris_math.py"), "--root", str(tmp_path), "--run", "test"]
    subprocess.run(cmd + ["start", "--question", "For real x, is x^2 nonnegative?"], check=True, capture_output=True)
    records = json.loads(subprocess.check_output(cmd + ["snapshot"]))
    data = subprocess.check_output(cmd + ["snapshot", "--jsonl"])
    assert list(map(json.loads, data.splitlines())) == records
    goal = next(r for r in records if r["kind"] == "goal")
    output = subprocess.check_output([sys.executable, "-B", str(ROOT / "skills/aris-analysis/scripts/routes.py"),
                                      "-", goal["ctx"], goal["id"]], input=data)
    report = json.loads(output)
    assert report["goal"]["id"] == goal["id"] and report["proof_verdict"] is None
