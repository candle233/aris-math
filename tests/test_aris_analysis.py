"""Integration and CLI unit tests for the aris-analysis skill."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
MAIN_DIR = REPO_ROOT / "skills" / "aris-analysis"
CODEX_DIR = REPO_ROOT / "skills" / "skills-codex" / "aris-analysis"

EXPECTED_REL_FILES = {
    "SKILL.md",
    "agents/openai.yaml",
    "assets/icon.svg",
    "references/audit.md",
    "references/loop.md",
    "references/CompactUniform.lean",
    "references/functional.md",
    "references/measure.md",
    "references/real.md",
    "scripts/routes.py",
    "scripts/loop.py",
    "scripts/scales.py",
}


def test_aris_analysis_mainline_and_codex_mirror_match() -> None:
    main_files = {
        p.relative_to(MAIN_DIR).as_posix()
        for p in MAIN_DIR.rglob("*")
        if p.is_file()
    }
    codex_files = {
        p.relative_to(CODEX_DIR).as_posix()
        for p in CODEX_DIR.rglob("*")
        if p.is_file()
    }
    assert main_files == EXPECTED_REL_FILES
    assert codex_files == EXPECTED_REL_FILES
    for rel in sorted(EXPECTED_REL_FILES):
        main_bytes = (MAIN_DIR / rel).read_bytes()
        codex_bytes = (CODEX_DIR / rel).read_bytes()
        assert not main_bytes.startswith(b"\xef\xbb\xbf"), f"{rel} must not have UTF-8 BOM"
        assert main_bytes == codex_bytes, f"mirror drift in {rel}"


def test_scales_cli_explicit_families() -> None:
    scales = MAIN_DIR / "scripts" / "scales.py"

    osc = subprocess.run(
        [sys.executable, str(scales), "oscillation", "1", "1"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert osc.returncode == 0, osc.stderr
    osc_data = json.loads(osc.stdout)
    assert osc_data["sup_norm"] == {"exponent": "-1", "limit": "zero"}
    assert osc_data["derivative_at_zero"] == {"exponent": "0", "limit": "one"}
    assert osc_data["proof_verdict"] is None

    spike = subprocess.run(
        [sys.executable, str(scales), "spike", "1/2", "1", "--p", "2"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert spike.returncode == 0, spike.stderr
    spike_data = json.loads(spike.stdout)
    assert spike_data["integral"] == {"exponent": "-1/2", "limit": "zero"}
    assert spike_data["lp_norm"] == {"exponent": "0", "limit": "one"}

    escape = subprocess.run(
        [sys.executable, str(scales), "escape", "1", "1", "--p", "inf"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert escape.returncode == 0, escape.stderr
    escape_data = json.loads(escape.stdout)
    assert escape_data["integral"] == {"exponent": "0", "limit": "one"}
    assert escape_data["lp_norm"] == {"exponent": "-1", "limit": "zero"}

    bad = subprocess.run(
        [sys.executable, str(scales), "oscillation", "1", "1", "--p", "2"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode != 0


def test_routes_cli_dependencies_changes_and_errors(tmp_path: Path) -> None:
    routes = MAIN_DIR / "scripts" / "routes.py"
    snapshot = tmp_path / "demo.jsonl"
    records = [
        {"id": "OPT@1", "ctx": "OPT@1", "kind": "context", "name": "ctx", "logic": "classical", "assumptions": ["compact K"]},
        {"id": "L1@1", "ctx": "OPT@1", "kind": "goal", "name": "lemma1", "statement": "equicontinuous"},
        {"id": "T@1", "ctx": "OPT@1", "kind": "goal", "name": "thm_v1", "statement": "uniform convergence v1"},
        {"id": "T@2", "ctx": "OPT@1", "kind": "goal", "name": "thm_v2", "statement": "uniform convergence v2", "derived_from": ["T@1"]},
        {"id": "R1@1", "ctx": "OPT@1", "kind": "route", "name": "finite_net", "head": "T@2", "needs": ["L1@1"]},
        {"id": "E1@1", "ctx": "OPT@1", "kind": "evidence", "name": "proof_pos", "target": "L1@1", "sign": "+", "stage": "reviewed", "detail": "checked"},
        {"id": "E2@1", "ctx": "OPT@1", "kind": "evidence", "name": "counterex", "target": "L1@1", "sign": "-", "stage": "reviewed", "detail": "gap"},
        {"id": "M1@1", "ctx": "OPT@1", "kind": "memory", "name": "note", "target": "T@2", "outcome": "open", "retry_if": "modulus fixed"},
    ]
    snapshot.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, str(routes), str(snapshot), "OPT@1", "T@2", "--changed", "L1@1"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["goal"] == {"id": "T@2", "evidence_ledger": "OPEN", "review_due": True}
    assert report["origin_only"] == ["T@1"]
    assert report["notes"] == ["M1@1"]
    assert report["upstream_conflicts"] == ["L1@1"]
    assert report["direct_recheck"] == ["L1@1"]
    assert report["downstream_recheck"] == ["T@2"]
    assert report["routes"][0]["changed_dependency"] is True
    assert report["routes"][0]["conflict_or_negative"] is True
    assert report["proof_verdict"] is None

    # Invalid reference must exit with code 2
    err = subprocess.run(
        [sys.executable, str(routes), str(snapshot), "OPT@1", "MISSING@1"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert err.returncode == 2
    assert "error" in json.loads(err.stderr)
