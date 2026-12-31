"""Public CLI tests for review-independence aggregation in paper audits."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
VERIFIER = REPO_ROOT / "tools" / "verify_paper_audits.sh"
AUDITS = {
    "PROOF_AUDIT.json": "proof-checker",
    "PAPER_CLAIM_AUDIT.json": "paper-claim-audit",
    "CITATION_AUDIT.json": "citation-audit",
    "KILL_ARGUMENT.json": "kill-argument",
}


def _family(model: str) -> str:
    if model.startswith("deterministic"):
        return "deterministic"
    if "claude" in model:
        return "anthropic"
    if "gemini" in model:
        return "google"
    if "deepseek" in model:
        return "deepseek"
    if "grok" in model:
        return "xai"
    if "gpt" in model or "codex" in model:
        return "openai"
    return "unknown"


def _write_audits(
    paper: Path,
    independence: str | None,
    verdict: str = "PASS",
    executor: str = "codex-gpt-5.5",
    reviewer: str | None = None,
    acceptance: str | None = None,
    reviewer_reasoning: str | None = "xhigh",
) -> None:
    source = paper / "main.tex"
    source.write_text("Theorem 1", encoding="utf-8")
    trace = paper / ".aris" / "traces" / "audit"
    trace.mkdir(parents=True)
    (trace / "response.md").write_text("review\n", encoding="utf-8")
    for filename, skill in AUDITS.items():
        selected_reviewer = reviewer or {
            "same-family": "gpt-5.5",
            "cross-family": "claude-opus-4-8",
            "deterministic": "deterministic:pytest",
        }.get(independence, "gpt-5.5")
        artifact = {
            "audit_skill": skill,
            "verdict": verdict,
            "reason_code": "test",
            "summary": "fixture",
            "audit_scope": {"required_inputs": ["main.tex"], "exceptions": {}},
            "audited_input_hashes": {"main.tex": hashlib.sha256(source.read_bytes()).hexdigest()},
            "trace_path": ".aris/traces/audit",
            "agent_id": "agent_019f",
            "reviewer_model": selected_reviewer,
            "reviewer_reasoning": reviewer_reasoning,
            "generated_at": "2026-07-10T00:00:00Z",
        }
        if independence is not None:
            artifact["review_independence"] = independence
            artifact["acceptance_status"] = acceptance or (
                "provisional" if independence == "same-family" else "accepted"
            )
            artifact["executor_model"] = executor
            artifact["executor_family"] = _family(executor)
            artifact["reviewer_family"] = _family(selected_reviewer)
        (paper / filename).write_text(json.dumps(artifact), encoding="utf-8")


def _verify(
    independence: str | None,
    verdict: str = "PASS",
    executor: str = "codex-gpt-5.5",
    reviewer: str | None = None,
    acceptance: str | None = None,
    reviewer_reasoning: str | None = "xhigh",
) -> tuple[subprocess.CompletedProcess[str], dict]:
    with tempfile.TemporaryDirectory() as d:
        paper = Path(d) / "paper"
        paper.mkdir()
        _write_audits(paper, independence, verdict, executor, reviewer, acceptance, reviewer_reasoning)
        result = subprocess.run(
            ["bash", str(VERIFIER), str(paper), "--assurance", "submission"],
            cwd=REPO_ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        report = json.loads((paper / ".aris" / "audit-verifier-report.json").read_text())
        return result, report


def test_same_family_green_audits_are_provisional_and_nonblocking():
    result, report = _verify("same-family")
    assert result.returncode == 0, result.stderr
    assert report["overall_assurance"] == "provisional"
    assert report["submission_blocking"] is False
    assert all(row["review_independence"] == "same-family" for row in report["audits"])


def test_cross_family_green_audits_are_accepted():
    result, report = _verify("cross-family")
    assert result.returncode == 0, result.stderr
    assert report["overall_assurance"] == "accepted"


def test_deterministic_label_cannot_acquit_semantic_audits():
    # these four audits are SEMANTIC — a self-reported deterministic:pytest
    # label is just metadata, not a verifier that ran; it must block, not acquit
    result, report = _verify("deterministic")
    assert result.returncode == 1
    assert report["overall_assurance"] == "blocked"
    result, report = _verify("deterministic", executor="local-tooling")
    assert result.returncode == 1
    assert report["overall_assurance"] == "blocked"


def _run_on(mutate) -> tuple[subprocess.CompletedProcess[str], dict]:
    """Like _verify('cross-family') but lets the test corrupt the paper dir first."""
    with tempfile.TemporaryDirectory() as d:
        paper = Path(d) / "paper"
        paper.mkdir()
        _write_audits(paper, "cross-family")
        mutate(paper)
        result = subprocess.run(
            ["bash", str(VERIFIER), str(paper), "--assurance", "submission"],
            cwd=REPO_ROOT, text=True, capture_output=True, check=False)
        report = json.loads((paper / ".aris" / "audit-verifier-report.json").read_text())
        return result, report


def test_non_object_json_artifact_blocks():
    # a bare [] is valid JSON but not an audit artifact — must fail CLOSED
    def corrupt(paper):
        (paper / sorted(AUDITS)[0]).write_text("[]", encoding="utf-8")
    result, report = _run_on(corrupt)
    assert result.returncode == 1
    assert report["overall_assurance"] == "blocked"


def test_pipe_injection_in_verdict_cannot_forge_pass():
    # A verdict crafted with separators must not smuggle a PASS or hide issues.
    def inject(paper):
        first = sorted(AUDITS)[0]
        art = json.loads((paper / first).read_text())
        art["verdict"] = "EVIL|PASS||True|cross-family"
        (paper / first).write_text(json.dumps(art), encoding="utf-8")
    result, report = _run_on(inject)
    assert result.returncode == 1
    assert report["overall_assurance"] == "blocked"
    assert all("EVIL" not in (row.get("verdict") or "") or row["verdict"] != "PASS"
               for row in report["audits"])
    assert all(row.get("verdict") != "PASS" or row["audit"] != sorted(AUDITS.values())[0]
               for row in report["audits"])


def test_legacy_unspecified_independence_is_conservatively_provisional():
    result, report = _verify(None)
    assert result.returncode == 0, result.stderr
    assert report["overall_assurance"] == "provisional"
    assert all(row["review_independence"] == "legacy-unspecified" for row in report["audits"])


def test_blocked_audit_remains_submission_blocking():
    result, report = _verify("same-family", verdict="BLOCKED")
    assert result.returncode == 1
    assert report["overall_assurance"] == "blocked"
    assert report["submission_blocking"] is True


def test_spoofed_cross_family_metadata_is_submission_blocking():
    result, report = _verify("cross-family", executor="codex-gpt-5.5", reviewer="gpt-5.5")
    assert result.returncode == 1
    assert report["overall_assurance"] == "blocked"
    assert all("cross_family_independence_mismatch" in row["issues"] for row in report["audits"])


def test_hostile_metadata_cannot_break_verifier_report_json():
    result, report = _verify('cross-family" injected')
    assert result.returncode == 1
    assert report["overall_assurance"] == "blocked"
    assert all(row["status"] == "HAS_ISSUES" for row in report["audits"])


def test_blocking_cross_family_reviews_allow_new_provisional_and_legacy_accepted_evidence():
    for reviewer in ("deepseek-flash", "grok-4.7-build"):
        for verdict in ("FAIL", "ERROR", "BLOCKED"):
            for acceptance in ("provisional", "accepted"):
                result, report = _verify(
                    "cross-family", verdict=verdict, reviewer=reviewer,
                    acceptance=acceptance, reviewer_reasoning=None,
                )
                assert result.returncode == 1, (reviewer, verdict, acceptance)
                assert report["overall_assurance"] == "blocked"
                assert report["submission_blocking"] is True
                assert all(row["status"] == "BLOCKING_VERDICT" for row in report["audits"])
                assert all(row["verdict"] == verdict for row in report["audits"])
                assert all(row["issues"] == [] for row in report["audits"])


def test_cross_family_positive_audits_require_accepted_classification():
    for verdict in ("PASS", "WARN"):
        result, report = _verify(
            "cross-family", verdict=verdict, reviewer="deepseek-flash",
            acceptance="provisional", reviewer_reasoning=None,
        )
        assert result.returncode == 1
        assert report["overall_assurance"] == "blocked"
        assert all(any("acceptance_status_mismatch" in issue for issue in row["issues"])
                   for row in report["audits"])


def test_unknown_actual_reasoning_is_allowed_without_weakening_model_identity():
    result, report = _verify(
        "cross-family", reviewer="deepseek-flash", reviewer_reasoning=None,
    )
    assert result.returncode == 0, result.stderr
    assert report["overall_assurance"] == "accepted"
    result, report = _verify(
        "cross-family", reviewer="mystery-reviewer", reviewer_reasoning=None,
    )
    assert result.returncode == 1
    assert report["overall_assurance"] == "blocked"
    assert all(any("unrecognized_model_family" in issue for issue in row["issues"])
               for row in report["audits"])


def test_provisional_negative_exception_never_waives_known_model_identity():
    result, report = _verify(
        "cross-family", verdict="ERROR", reviewer="mystery-reviewer",
        acceptance="provisional", reviewer_reasoning=None,
    )
    assert result.returncode == 1
    assert report["overall_assurance"] == "blocked"
    assert all(any("unrecognized_model_family" in issue for issue in row["issues"])
               for row in report["audits"])


def test_missing_reasoning_key_is_not_equivalent_to_unknown_actual_effort():
    def remove_reasoning(paper):
        for filename in AUDITS:
            path = paper / filename
            data = json.loads(path.read_text())
            del data["reviewer_reasoning"]
            path.write_text(json.dumps(data))
    result, report = _run_on(remove_reasoning)
    assert result.returncode == 1
    assert all("missing_field:reviewer_reasoning" in row["issues"] for row in report["audits"])


def test_same_family_blocking_audits_cannot_claim_accepted():
    result, report = _verify("same-family", verdict="FAIL", acceptance="accepted")
    assert result.returncode == 1
    assert all(any("acceptance_status_mismatch" in issue for issue in row["issues"])
               for row in report["audits"])


def test_null_actual_model_blocks_even_when_reasoning_is_legitimately_unknown():
    def remove_actual_model(paper):
        for filename in AUDITS:
            path = paper / filename
            data = json.loads(path.read_text())
            data["reviewer_model"] = None
            data["reviewer_family"] = "unknown"
            data["reviewer_reasoning"] = None
            path.write_text(json.dumps(data))
    result, report = _run_on(remove_actual_model)
    assert result.returncode == 1
    assert report["overall_assurance"] == "blocked"
    assert all(any("unrecognized_model_family" in issue for issue in row["issues"])
               for row in report["audits"])


def _check_paper(paper: Path, expected_code: int, *, mode="submission", inventory=False):
    args = ["bash", str(VERIFIER), str(paper), "--assurance", mode]
    if inventory:
        args.append("--manifest-only")
    result = subprocess.run(args, cwd=REPO_ROOT, capture_output=True, encoding="utf-8")
    assert result.returncode == expected_code, result.stderr
    filename = "audit-input-manifest.json" if inventory else "audit-verifier-report.json"
    report = json.loads((paper / ".aris" / filename).read_text(encoding="utf-8"))
    if not inventory and expected_code == 1:
        assert report["overall_assurance"] == "blocked"
        assert report["submission_blocking"] is True
    return report


def _set_inputs(paper: Path, names):
    # Compute expected hashes independently of the verifier's manifest.
    for filename in AUDITS:
        path = paper / filename
        data = json.loads(path.read_text(encoding="utf-8"))
        data["audit_scope"] = {"required_inputs": list(names), "exceptions": {}}
        data["audited_input_hashes"] = {
            name: "sha256:" + hashlib.sha256((paper / name).read_bytes()).hexdigest()
            for name in names
        }
        path.write_text(json.dumps(data), encoding="utf-8")


def test_s1_to_s5_included_theorem_must_be_fresh_and_covered_before_and_after_edit():
    with tempfile.TemporaryDirectory() as d:
        paper = Path(d)
        _write_audits(paper, "cross-family")
        (paper / "main.tex").write_text(r"\input{theorem.tex}", encoding="utf-8")
        theorem = paper / "theorem.tex"
        theorem.write_text("$1=1$", encoding="utf-8")
        _set_inputs(paper, ["main.tex", "theorem.tex"])
        report = _check_paper(paper, 0)
        assert report["overall_assurance"] == "accepted"
        assert all(row["coverage"]["status"] == "complete" for row in report["audits"])

        theorem.write_text("$1=2$", encoding="utf-8")
        stale = _check_paper(paper, 1)
        for row in stale["audits"]:
            assert row["status"] == "STALE"
            assert row["coverage"]["stale_inputs"] == ["theorem.tex"]
            assert row["coverage"]["covered_inputs"] == ["main.tex"]

        # Neither the four reviewers nor a tampered prior inventory can
        # override current discovery, even before the omitted file changes.
        _set_inputs(paper, ["main.tex"])
        (paper / ".aris" / "audit-input-manifest.json").write_text('{"required_inputs":["main.tex"]}')
        for claim in ("$1=1$", "$1=2$"):
            theorem.write_text(claim, encoding="utf-8")
            report = _check_paper(paper, 1)
            for row in report["audits"]:
                assert row["status"] == "INCOMPLETE_COVERAGE"
                assert row["coverage"]["status"] == "partial"
                assert row["coverage"]["covered_inputs"] == ["main.tex"]
                assert row["coverage"]["missing_inputs"] == ["theorem.tex"]


def test_empty_hashes_and_blank_or_empty_traces_cannot_pass_even_for_not_applicable():
    with tempfile.TemporaryDirectory() as d:
        paper = Path(d)
        _write_audits(paper, "cross-family", verdict="NOT_APPLICABLE")
        path = paper / "CITATION_AUDIT.json"
        data = json.loads(path.read_text())
        path.write_text(json.dumps(dict(data, audited_input_hashes={})))
        row = _check_paper(paper, 1)["audits"][2]
        assert "empty_audited_input_hashes" in row["issues"]
        assert row["coverage"]["status"] == "none"

        empty = paper / ".aris" / "empty"
        (empty / "nested").mkdir(parents=True)
        (empty / "blank.md").write_text(" \n")
        (empty / "001-audit.meta.json").write_text('{"trace":"metadata"}')
        (empty / "001-audit.request.json").write_text('{"prompt":"review"}')
        (empty / ".last-call").write_text("1")
        for trace in ("", None, " \t", ".", ".aris", ".aris/empty", ".aris/empty/blank.md",
                      "main.tex", ".aris/audit-verifier-report.json", "absent"):
            path.write_text(json.dumps(dict(data, trace_path=trace)))
            report = _check_paper(paper, 1)
            assert any(x.startswith("trace_path_") for x in report["audits"][2]["issues"])
        draft = _check_paper(paper, 0, mode="draft")
        assert draft["any_problem"] and draft["overall_assurance"] == "provisional"


def test_static_inventory_follows_transitive_inputs_and_keeps_math_attachments():
    with tempfile.TemporaryDirectory() as d:
        paper = Path(d) / "my paper"
        files = {
            "main.tex": (
                r"\input{sections/body.inc} \bibliography{refs} \includegraphics[width=1cm]{fig}"
                "\n" r"% \input{ignored}" "\n" r"\verb|\input{ignored}|"
            ),
            "sections/body.inc": r"\subimport{details/}{lemma.inc} \input ../outside.txt",
            "sections/details/lemma.inc": r"\input{sections/body.inc}",
            "refs.bib": "citation",
            "fig.png": "figure",
            "tables/metrics.json": "generated",
            "appendix/details.pdf": "math appendix",
            "supplement.pdf": "submitted separately",
            "proof-notes.md": "standalone proof",
            "theory/Lemma.lean": "formal proof",
            "proofs/justification.md": "proof",
            ".aris/audit-inputs.json": '{"inputs":["../external.proof"]}',
            "../outside.txt": "included",
            "../external.proof": "registered",
        }
        for name, content in files.items():
            path = paper / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        (paper / ".aris" / "prior-run.tex").write_text("unrelated")
        inventory = _check_paper(paper, 0, inventory=True)
        expected = {(paper / name).resolve().as_posix() if name.startswith("../") else name
                    for name in files}
        assert set(inventory["required_inputs"]) == expected
        assert set(inventory["input_hashes"]) == expected
        assert inventory["source"] == "static"


def test_recorder_adds_dynamic_inputs_but_cannot_hide_static_inputs_or_go_stale():
    with tempfile.TemporaryDirectory() as d:
        paper = Path(d) / "space in path"
        paper.mkdir()
        _write_audits(paper, "cross-family")
        main = paper / "main.tex"
        main.write_text(r"\input{\dynamic} \input{visible.inc}")
        (paper / "visible.inc").write_text("required")
        (paper / "build").mkdir()
        (paper / "resolved input.raw").write_text("generated")
        assert any(issue.startswith("unresolved_reference:") for issue in
                   _check_paper(paper, 1, inventory=True)["issues"])
        recorder = paper / "build/main.fls"
        recorder.write_text("INPUT main.tex\nINPUT visible.inc\n")
        assert any(issue.startswith("unresolved_reference:") for issue in
                   _check_paper(paper, 1, inventory=True)["issues"])
        recorder.write_text(
            f"PWD {paper.as_posix()}\nINPUT ./main.tex\nINPUT resolved input.raw\n"
            "INPUT /usr/share/texlive/texmf-dist/article.cls\nOUTPUT main.pdf\n", encoding="utf-8")
        inventory = _check_paper(paper, 0, inventory=True)
        assert inventory["source"] == "recorder+static"
        assert inventory["required_inputs"] == ["main.tex", "resolved input.raw", "visible.inc"]
        _set_inputs(paper, ["main.tex", "visible.inc"])
        report = _check_paper(paper, 1)
        assert all(row["coverage"]["missing_inputs"] == ["resolved input.raw"]
                   for row in report["audits"])
        _set_inputs(paper, inventory["required_inputs"])
        assert _check_paper(paper, 0)["overall_assurance"] == "accepted"
        os.utime(recorder, (1, 1))
        stale = _check_paper(paper, 1)
        assert any(issue.startswith("stale_recorder:") for issue in stale["input_manifest"]["issues"])
        recorder.write_text("OUTPUT main.pdf\n")
        assert "missing_recorder_source:build/main.fls" in _check_paper(paper, 1)["input_manifest"]["issues"]


def test_exceptions_and_audit_specific_inputs_cannot_silently_waive_partial_work():
    with tempfile.TemporaryDirectory() as d:
        paper = Path(d)
        _write_audits(paper, "cross-family")
        path = paper / "PAPER_CLAIM_AUDIT.json"
        data = json.loads(path.read_text())
        data["audit_scope"]["required_inputs"].append("run.json")
        data["audit_scope"]["exceptions"] = {"run.json": "unavailable at review time"}
        path.write_text(json.dumps(data))
        report = _check_paper(paper, 1)
        assert [r["coverage"]["status"] for r in report["audits"]] == [
            "complete", "partial", "complete", "complete"]
        row = report["audits"][1]
        assert row["coverage"]["exceptions"] == data["audit_scope"]["exceptions"]
        assert row["coverage"]["missing_inputs"] == ["run.json"]

        data["audit_scope"]["exceptions"] = {"run.json": "  "}
        path.write_text(json.dumps(data))
        assert "invalid_scope_exception:run.json" in _check_paper(paper, 1)["audits"][1]["issues"]
        data["audit_scope"]["exceptions"] = {}
        path.write_text(json.dumps(data))
        assert "missing_required_input:run.json" in _check_paper(paper, 1)["audits"][1]["issues"]


def test_absent_manuscript_and_missing_literal_dependencies_block():
    with tempfile.TemporaryDirectory() as d:
        paper = Path(d)
        assert "empty_input_manifest" in _check_paper(paper, 1, inventory=True)["issues"]
        _write_audits(paper, "cross-family")
        (paper / "main.tex").write_text(r"\include{missing}")
        _set_inputs(paper, ["main.tex"])
        assert "missing_reference:main.tex:missing" in _check_paper(paper, 1)["input_manifest"]["issues"]


def test_invalid_scope_keeps_valid_partial_evidence():
    def mutate(paper):
        path = paper / "KILL_ARGUMENT.json"
        data = json.loads(path.read_text())
        data["audit_scope"]["required_inputs"].append(None)
        data["audited_input_hashes"][" "] = "bad"
        path.write_text(json.dumps(data))
    result, report = _run_on(mutate)
    assert result.returncode == 1
    row = report["audits"][-1]
    assert row["coverage"]["status"] == "partial"
    assert row["coverage"]["covered_inputs"] == ["main.tex"]
    assert "invalid_input_path" in row["issues"]


def test_complete_v2_hashes_without_explicit_scope_are_provisional():
    def mutate(paper):
        path = paper / "PROOF_AUDIT.json"
        data = json.loads(path.read_text())
        del data["audit_scope"]
        path.write_text(json.dumps(data))
    result, report = _run_on(mutate)
    assert result.returncode == 0
    assert report["overall_assurance"] == "provisional"
    assert report["audits"][0]["coverage"]["implicit_scope"]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    passed = failed = 0
    for test in tests:
        try:
            test()
            print(f"  PASS {test.__name__}")
            passed += 1
        except Exception as exc:  # noqa: BLE001
            print(f"  FAIL {test.__name__}: {exc}")
            failed += 1
    print(f"\n{passed} passed, {failed} failed")
    raise SystemExit(1 if failed else 0)
