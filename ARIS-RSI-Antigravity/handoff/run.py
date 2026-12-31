#!/usr/bin/env python3
"""Prepare and compare local trees only. Never install, publish, or promote a patch."""
import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
sys.dont_write_bytecode = True
from probes import assess, suites

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ORIG, MATH, WORK, OUT = ROOT/"aris", ROOT/"math", ROOT/"work/aris", ROOT/"out"
SKIP = {".git", ".aris", ".venv", "venv", ".mypy_cache", "__pycache__", ".pytest_cache",
        ".ruff_cache", ".DS_Store", "node_modules", ".idea", ".vscode", ".lake", ".claude", ".agent"}
def ignore(folder, names):
    return [n for n in names if n in SKIP or n.endswith((".pyc", ".sqlite", ".sqlite3"))]


def files(folder):
    result = {}
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError(f"Missing or linked directory: {folder.name}")
    for d, dirs, entries in os.walk(folder):
        dirs[:] = sorted(set(dirs)-set(ignore(d,dirs)))
        for name in dirs + entries:
            f = Path(d)/name
            if f.is_symlink():
                raise ValueError(f"Unexpected symlink: {name}")
        for name in sorted(set(entries)-set(ignore(d,entries))):
            f = Path(d)/name
            if not f.is_file() or name == ".env" or name.endswith((".pem", ".key")):
                raise ValueError(f"Unexpected file: {name}")
            result[f.relative_to(folder).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    return result


def verify():
    lock = json.loads((HERE/"sources.json").read_text(encoding="utf-8"))
    for directory in ("aris", "math"):
        old, new = lock["sha256"][directory], files(ROOT/directory)
        changed = sorted(k for k in set(old)|set(new) if old.get(k) != new.get(k))
        if changed:
            raise ValueError(f"{directory} reference changed: {changed[:5]}. Use a clean extraction.")
    for name, expected in lock["checks"].items():
        if hashlib.sha256((HERE/name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Check file changed: {name}")
    return lock


def clean_env(temp):
    home = temp/"home"
    home.mkdir()
    return dict(HOME=str(home), USERPROFILE=str(home), PATH=os.environ.get("PATH", os.defpath),
                TMPDIR=str(temp), CLAUDE_PROJECT_DIR=str(temp), PYTHONUTF8="1", PYTHONNOUSERSITE="1",
                PYTHONDONTWRITEBYTECODE="1", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", LC_ALL="C.UTF-8")


def save(name, ext, data):
    OUT.mkdir(exist_ok=True)
    if OUT.is_symlink():
        raise ValueError("out must be a local directory")
    for i in range(1, 10000):
        f = OUT/f"{name}-{i:03d}.{ext}"
        try:
            with f.open("xb") as fp:
                fp.write(data)
            print(f.relative_to(ROOT).as_posix())
            return f
        except FileExistsError:
            continue
    raise ValueError("Move earlier runs to an archive first.")


def patch(temp, env, before, after):
    if before == after:
        raise ValueError("No content changes to export")
    if not shutil.which("git"):
        raise ValueError("Git is needed only to export the patch")
    a, b = temp/"a", temp/"b"
    for src, dst in [(ORIG,a), (WORK,b)]:
        shutil.copytree(src,dst,ignore=ignore)
    def git(cwd,*args,stdin=None):
        p = subprocess.run(["git","-c","core.autocrlf=false", *args],cwd=cwd,env=env,
                           input=stdin,capture_output=True,timeout=90)
        if p.returncode not in ([1] if args[0]=="diff" else [0]):
            raise ValueError(p.stderr.decode("utf-8","replace")[-600:] or "Failed to generate or replay patch")
        return p.stdout
    diff = git(temp,"diff","--binary","--no-index","--no-prefix","--no-ext-diff","--no-textconv","--","a","b")
    # Apply only on a fresh disposable copy, even when the extracted package is inside a repository.
    git(a,"init","-q")
    git(a,"apply","--check","-",stdin=diff)
    git(a,"apply","-",stdin=diff)
    if files(a) != after:
        raise ValueError("Patch replay differed from the candidate")
    save("candidate","patch",diff)
    print("Local replay matched. Review every changed path before sharing. No approval or promotion.")


def main(action):
    lock = verify()
    if (ROOT/"work").is_symlink():
        raise ValueError("work must be a local directory")
    if action == "prepare":
        if WORK.exists():
            raise ValueError("work/aris exists. Reuse it or unpack a second copy. No files overwritten.")
        shutil.copytree(ORIG,WORK,ignore=ignore)
        print("Created work/aris. Edit only the candidate and your own reports.")
        return 0
    target = ORIG if action == "baseline" else WORK
    original, now = lock["sha256"]["aris"], files(target)
    changes = sorted(p for p in set(now)|set(original) if original.get(p)!=now.get(p))
    with tempfile.TemporaryDirectory(prefix="rsi-public-") as tmp:
        temp = Path(tmp)
        env = clean_env(temp)
        if action == "export":
            patch(temp,env,original,now)
            return 0
        repo = temp/"aris"
        shutil.copytree(target,repo,ignore=ignore)
        math = temp/"math"
        shutil.copytree(MATH,math,ignore=ignore)
        # Keep the original three test files as the fixed comparator. New tests run separately.
        for name in ("test_trigger_eval.py", "test_corpus_write_guard.py", "test_provenance.py"):
            (repo/"tests").mkdir(exist_ok=True)
            shutil.copyfile(ORIG/"tests"/name,repo/"tests"/name)
        original_tests = suites(repo,math,env)
        probes = assess(repo,temp,env)
    failed = [r["name"] for r in original_tests if not r["ok"]]+[p["id"] for p in probes if not p["ok"]]
    payload = dict(phase=action, input="public_synthetic", source_commit=lock["git_commit"],
                   python=platform.python_version(), platform=platform.system(),
                   changed_paths=changes, suites=original_tests, probes=probes, open_findings=failed,
                   public_checks_pass=not failed, full_lean="NOT_RUN", independent_review="NOT_RUN",
                   holdout="NOT_RUN", promotion_authorized=False)
    save(action,"json",(json.dumps(payload,ensure_ascii=False,indent=2)+"\n").encode())
    for case in original_tests + probes:
        print("PASS" if case["ok"] else "FAIL", case.get("name") or case.get("id"))
    print(f"Open findings: {len(failed)}. Public checks only. No promotion.")
    return int(bool(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["baseline","prepare","candidate","export"])
    try:
        sys.exit(main(parser.parse_args().action))
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired, KeyError) as exc:
        print(f"INCOMPLETE: {exc}",file=sys.stderr)
        sys.exit(2)
