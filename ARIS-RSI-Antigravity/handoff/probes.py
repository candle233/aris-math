"""Black-box checks for public, synthetic Workflow M cases. No real client invocation."""
import json
import re
import secrets
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = {row["case"]: row for row in map(json.loads, (HERE/"hook_cases.jsonl").read_text(encoding="utf-8").splitlines())}


def invoke(command, cwd, env, stdin="", timeout=90):
    return subprocess.run(command, cwd=cwd, env=env, input=stdin, capture_output=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def suites(repo, math, env):
    jobs = [
        ("trigger", repo, ["tests/test_trigger_eval.py"], 19),
        ("guard", repo, ["tests/test_corpus_write_guard.py"], 4),
        ("provenance", repo, ["tests/test_provenance.py"], 17),
        ("inventory", repo, ["tools/check_skills_inventory.py"], None),
        ("math_quick", math, ["-m", "unittest", "-v"], 53),
    ]
    output = []
    for name, base, args, minimum in jobs:
        # Hide toolchains even if elan is installed. Full Lean checks have a separate command.
        local = dict(env, PATH=str(Path(env["HOME"])/"no-external-toolchain")) if base == math else env
        r = invoke([sys.executable, *args], base, local)
        s = r.stdout + r.stderr
        total = re.search(r"Ran (\d+) tests?", s)
        other = re.search(r"(\d+) passed, (\d+) failed", s)
        skipped = re.search(r"skipped=(\d+)", s)
        skips = int(skipped[1]) if skipped else 0
        n = int(total[1]) - skips if total else (int(other[1]) if other else None)
        ok = r.returncode == 0 and (minimum is None or (n is not None and n >= minimum))
        if other and int(other[2]):
            ok = False
        item = dict(name=name, command="python3 " + " ".join(args), cwd=base.name,
                    returncode=r.returncode, passed_if_ok=n if ok else None, skipped=skips, ok=ok)
        if not ok:
            item["tail"] = s[-1800:]
        output.append(item)
    return output


def failed(row):
    flags = (row.get(k) for k in ("event", "outcome", "status", "result", "hook_event_name", "hook_event"))
    return (any(str(x).lower() in ("failed", "failure", "error", "tool_failure", "posttoolusefailure",
                                   "skill_failure", "codex_failure") for x in flags)
            or row.get("success") is False or row.get("ok") is False or row.get("failed") is True
            or row.get("is_error") is True)


def assess(repo, temp, base_env):
    checks = []
    def check(key, ok, observed):
        checks.append(dict(id=key, ok=bool(ok), observed=observed))

    def replay(name, keys, previous=None):
        project = temp/name/"demo"
        home = temp/name/"home"
        project.mkdir(parents=True)
        home.mkdir(parents=True)
        env = dict(base_env, HOME=str(home), USERPROFILE=str(home), CLAUDE_PROJECT_DIR=str(project))
        meta = project/".aris/meta"
        if previous:
            meta.mkdir(parents=True)
            (meta/".last_optimize_model").write_text(previous, encoding="utf-8")
        markers = {}
        def call(tool, payload=""):
            r = invoke(["bash", str(repo/"tools/meta_opt"/tool)], project, env, payload, 15)
            if r.returncode:
                raise RuntimeError(f"{tool} exited {r.returncode}: {r.stderr[-400:]}")
            return r.stdout.strip()

        for i, key in enumerate(keys):
            sid = "synthetic-" + str(i)
            raw = dict(FIXTURES[key], session_id=sid)
            raw.pop("case")
            if "tool_name" in raw:
                raw["tool_use_id"] = "tool-" + sid
            marker = "SYNTHETIC_" + secrets.token_hex(8)
            payload = json.dumps(raw, ensure_ascii=False)
            if "{marker}" in payload:
                markers[key] = marker
            call("log_event.sh", payload.replace("{marker}", marker))
        rows = [json.loads(x) for x in (meta/"events.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        global_dir = home/".aris/meta"
        blobs = [p.read_bytes() for p in global_dir.rglob("*") if p.is_file() and not p.is_symlink()]
        leaks = sorted(k for k, marker in markers.items() if any(marker.encode() in b for b in blobs))
        return rows, leaks, call("check_ready.sh")

    keys = [k for k in FIXTURES if k != "model"]
    rows, leaks, _ = replay("types", keys)
    # Correlate tool events by synthetic session; do not require storage of raw prompts.
    for key, event in [("skill_fail", "skill_invoke"), ("mcp_fail", "codex_call"), ("bash_fail", None),
                       ("skill_ok", "skill_invoke"), ("mcp_ok", "codex_call")]:
        sid = "synthetic-" + str(keys.index(key))
        hits = [r for r in rows if r.get("session", r.get("session_id")) == sid]
        row = hits[0] if len(hits) == 1 else {}
        skill_match = not key.startswith("skill") or row.get("skill") == "proof-checker"
        typed = row.get("tool", row.get("tool_name")) == FIXTURES[key]["tool_name"]
        correct = failed(row) if key.endswith("_fail") else (not failed(row) and row.get("event") == event)
        check(key, len(hits) == 1 and typed and skill_match and correct,
              dict(records=len(hits), event=row.get("event"), failure_detected=failed(row), tool_identified=typed))
    check("global_minimization", not leaks, {"raw_marker_seen_in_global_meta": leaks})

    for name, cases, expected, model in [
        ("five_failures", ["skill_fail"]*5, False, None),
        ("four_successes", ["skill_ok"]*4, False, None),
        ("five_successes", ["skill_ok"]*5, True, None),
        ("model_changed", ["model"], True, "old-synthetic-model"),
        ("model_unchanged", ["model"], False, "new-synthetic-model"),
    ]:
        result, _, advisory = replay(name, cases, model)
        captured = len(result) == len(cases)
        if cases[0].startswith("skill"):
            captured &= all(r.get("skill") == "proof-checker" for r in result)
        check(name, captured and bool(advisory) == expected,
              dict(project_events=len(result), reminder=bool(advisory), message=advisory[:360]))
    q = json.loads((repo/"tools/meta_opt/trigger_evals.sample.json").read_text(encoding="utf-8"))
    active = {k:v for k,v in q.items() if not k.startswith("_")}
    names = {p.parent.name for p in (repo/"skills").glob("*/SKILL.md")}
    missing = sorted(set(active)-names)
    valid = all(isinstance(v,list) and v and all(isinstance(x,str) and x.strip() for x in v) for v in active.values())
    n = sum(len(v) for v in active.values() if isinstance(v,list))
    check("sample_inventory", valid and not missing and len(active) >= 5 and n >= 15,
          dict(missing=missing, skills=len(active), queries=n))
    return checks
