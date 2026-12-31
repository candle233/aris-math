"""Offline proof-checker format fixtures. They assert provenance mechanics only."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from tools import research_wiki as wiki
from tools.math_loop.proof import handoff, review
from tools.math_loop.session import Replay, Session


CTX = {"id": "Trading@1", "ctx": "Trading@1", "kind": "context", "name": "predictability",
       "logic": "classical", "assumptions": ["information available at t-1"]}


def goal(slug="holding", context=CTX):
    return {"id": slug.upper() + "@1", "ctx": context["id"], "kind": "goal", "name": slug,
            "statement": f"{slug} is measurable", "scope": "at trade time", "quantifiers": ["all t"],
            "wiki_goal": slug + "@1"}


@pytest.fixture
def root(tmp_path):
    wiki.init_wiki(tmp_path / "research-wiki")
    return tmp_path


def audit(root, slug="holding", *, context=CTX, routes=None, outcome="verified", edit=None, run=None):
    """Synthesize one single-claim artifact with actual proof input and reviewer files."""
    row = goal(slug, context)
    path = root / "review runs" / (run or slug) / "PROOF_AUDIT.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    proof = path.parent / "proof.tex"
    proof.write_text("synthetic proof for " + slug, encoding="utf8")
    claim = {k: row[k] for k in ("statement", "scope")}
    claim.update(target=row["wiki_goal"], status=outcome if outcome in ("verified", "refuted") else "unproven")
    traces = path.parent / "traces"
    traces.mkdir(exist_ok=True)
    if outcome == "verified":
        claim["routes"] = [{"name": name, "needs": needs, "trace": f"traces/{name}.md"}
                           for name, needs in (routes or {"direct": []}).items()]
    elif outcome == "refuted":
        claim["counterexample"] = "traces/witness.md"
    else:
        claim["trace"] = "traces/report.md"
    for item in claim.get("routes", [claim]):
        trace = path.parent / item.get("trace", item.get("counterexample"))
        trace.write_text("synthetic reviewer response for " + trace.stem, encoding="utf8")
    same = outcome == "provisional"
    passed = outcome in ("provisional", "verified")
    doc = {
        "audit_skill": "proof-checker", "verdict": "PASS" if passed else "FAIL",
        "reason_code": "all_proofs_complete" if passed else "critical_gap", "summary": "offline test",
        "audit_scope": {"required_inputs": ["proof.tex"], "exceptions": {}},
        "audited_input_hashes": {"proof.tex": "sha256:" + hashlib.sha256(proof.read_bytes()).hexdigest()},
        "trace_path": "traces", "thread_id": "synthetic-review-1", "executor_model": "gpt-6",
        "executor_family": "openai", "reviewer_model": "codex" if same else "claude-sonnet",
        "reviewer_family": "openai" if same else "anthropic", "reviewer_reasoning": "ultra",
        "review_independence": "same-family" if same else "cross-family",
        "acceptance_status": "provisional" if same else "accepted",
        "generated_at": "2025-01-01T00:00:00Z",
        "details": {"theorems_audited": 1, "issues": [] if passed else [{"severity": "FATAL"}],
                    "math_loop": handoff(context, row), "wiki_claim": claim},
    }
    if edit:
        edit(doc)
    path.write_text(json.dumps(doc), encoding="utf8")
    wiki.add_claim(root / "research-wiki", slug, slug, status=claim["status"], provenance=str(path),
                   statement=row["statement"], scope=row["scope"], update_on_exist=True)
    return path


def test_current_evidence_is_bound_to_exact_semantics(root):
    path = audit(root)
    row = goal()
    assert review(root, CTX, {k: v for k, v in row.items() if k != "wiki_goal"}) is None
    result = review(root, CTX, row)
    assert result["reusable"] and result["acceptance_status"] == "accepted"
    assert result["proof_verdict"] is None and result["sources"] and result["witness"]
    for key, value in (("statement", "nonmeasurable"), ("scope", ""), ("id", "HOLDING@2"),
                       ("wiki_goal", "holding"), ("quantifiers", ["some t"])):
        assert not review(root, CTX, dict(row, **{key: value}))["reusable"]
    for context in (dict(CTX, assumptions=[]), dict(CTX, assumptions=["observe at t"]),
                    dict(CTX, logic="other"), {k: v for k, v in CTX.items() if k != "assumptions"}):
        assert not review(root, context, row)["reusable"]
    (path.parent / "proof.tex").write_text("changed", encoding="utf8")
    assert not review(root, CTX, row)["reusable"]
    assert not wiki.check_claim(root / "research-wiki", "holding")["reusable"]


@pytest.mark.parametrize("outcome", ["provisional", "rejected", "refuted"])
def test_review_disposition_is_separate_from_truth(root, outcome):
    path = audit(root, outcome=outcome)
    report = review(root, CTX, goal())
    assert not report["reusable"] and report["proof_verdict"] is None
    assert report["acceptance_status"] == ("accepted" if outcome == "refuted" else outcome)
    assert report["provisional"] == (outcome == "provisional")
    assert report["current"] == ("refuted" if outcome == "refuted" else "review_required")
    path.unlink()
    assert review(root, CTX, goal())["acceptance_status"] == "unavailable"


@pytest.mark.parametrize("edit", [
    lambda d: d.update(audit_skill="knowledge-search"),
    lambda d: d.update(reviewer_model="codex"),
    lambda d: d.update(reviewer_model="deterministic:lean", reviewer_family="deterministic"),
    lambda d: d.update(verdict="ERROR"),
    lambda d: d.update(audited_input_hashes={}),
    lambda d: d.update(acceptance_status="provisional"),
    lambda d: d.update(expires_at="2025-01-01T10:00:00Z"),
    lambda d: d.update(trace_path="proof.tex"),
    lambda d: d["audit_scope"]["required_inputs"].append("missing.tex"),
    lambda d: d["details"]["math_loop"]["goal"].update(statement="other"),
    lambda d: d["details"]["wiki_claim"]["routes"][0].update(trace="proof.tex"),
    lambda d: d["details"].update(coverage_complete=False),
    lambda d: d.update(review_status="unavailable"),
    lambda d: d["details"].update(issues=[{"severity": "CRITICAL"}]),
])
def test_false_upgrades_are_rejected_before_any_write(root, edit):
    with pytest.raises((ValueError, RuntimeError)):
        audit(root, edit=edit)
    assert not (root / "research-wiki/claims/holding.md").exists()


def test_reload_dependency_withdrawal_context_and_independent_witness(root):
    audit(root, "past")
    audit(root, "future", context=dict(CTX, assumptions=["information at t+1"]))
    audit(root, "aux")
    audit(root, routes={"first": ["past@1"], "invalid": ["future@1"], "alternative": ["aux@1"]})
    audit(root, "conclusion", routes={"compose": ["holding@1"]})
    wiki.add_claim(root / "research-wiki", "past", "past", status="retracted", update_on_exist=True)
    report = review(root, CTX, goal())
    assert report["reusable"] and [r["name"] for r in report["routes"] if r["reusable"]] == ["alternative"]
    assert review(root, CTX, goal("conclusion"))["reusable"]
    (root / "review runs/aux/traces/direct.md").write_text("changed")
    assert not review(root, CTX, goal("conclusion"))["reusable"]
    assert not wiki.check_claim(root / "research-wiki", "holding")["reusable"]


def test_truncating_a_dependency_list_cannot_resurrect_a_route(root):
    audit(root, "prior")
    audit(root, routes={"estimate": ["prior@1"]})
    edges = root / "research-wiki/graph/edges.jsonl"
    original = edges.read_bytes()
    for broken in (b"", original + b'{"from":"claim:holding",'):
        edges.write_bytes(broken)
        assert not review(root, CTX, goal())["reusable"]
        assert not wiki.check_claim(root / "research-wiki", "holding")["reusable"]


def test_receipt_detects_a_truncated_ledger_even_at_a_valid_line_boundary(root):
    audit(root, routes={"first": [], "second": []})
    ledger = root / "research-wiki/graph/claims.jsonl"
    original = ledger.read_bytes()
    assert review(root, CTX, goal())["reusable"]
    # Both a whole route and its evidence disappear. The remaining lines alone
    # form a syntactically valid graph with one apparently independent proof.
    ledger.write_bytes(b"".join(original.splitlines(keepends=True)[:-2]))
    assert not review(root, CTX, goal())["reusable"]
    assert not wiki.check_claim(root / "research-wiki", "holding")["reusable"]
    # Explicitly withdrawn evidence remains in history and invalidates only
    # its own route. The complete graph still justifies the first route.
    rows = [json.loads(line) for line in original.splitlines()]
    rows[-1]["stage"] = "withdrawn"
    ledger.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf8")
    report = review(root, CTX, goal())
    assert report["reusable"] and [r["name"] for r in report["routes"] if r["reusable"]] == ["first"]


def test_an_accepted_claim_cannot_be_overwritten_by_provisional_review(root):
    audit(root)
    ledger = root / "research-wiki/graph/claims.jsonl"
    original = ledger.read_bytes()
    with pytest.raises(RuntimeError, match="provisional"):
        audit(root, outcome="provisional", run="separate-attempt")
    assert ledger.read_bytes() == original and review(root, CTX, goal())["reusable"]


def test_unscoped_receipt_cannot_grant_loop_acceptance(root):
    (root / "trace.txt").write_text("older trace")
    receipt = root / "claim.json"
    row = goal()
    receipt.write_text(json.dumps({"target": row["wiki_goal"], "scope": row["scope"],
                                   "statement": row["statement"], "status": "verified",
                                   "routes": [{"name": "old", "needs": [], "trace": "trace.txt"}]}))
    wiki.add_claim(root / "research-wiki", "holding", "holding", statement=row["statement"],
                   scope=row["scope"], provenance=str(receipt), status="verified")
    assert not review(root, CTX, row)["reusable"]
    audit(root, "summary", routes={"old": ["holding@1"]})
    assert not review(root, CTX, goal("summary"))["reusable"]


def test_migration_cli_preview_apply_undo_preserves_history(root):
    audit(root)
    wiki_root = root / "research-wiki"
    page = wiki_root / "claims/old.md"
    page.write_text("---\nstatus: verified\n---\n## Statement\nOld lemma\n## Honest scope\nK")

    def snapshot():
        return {p.relative_to(wiki_root): p.read_bytes() for p in wiki_root.rglob("*") if p.is_file()}

    def command(*flags):
        output = subprocess.check_output([sys.executable, "-B", wiki.__file__, "migrate_claims",
                                          str(wiki_root), *flags], cwd=root)
        return json.loads(output)

    original = snapshot()
    preview = command()
    assert snapshot() == original and list(preview["claims"]) == ["old@1"]
    assert command("--apply")["changed"]
    applied = snapshot()
    assert not command("--apply")["changed"] and snapshot() == applied
    legacy = wiki.check_claim(wiki_root, "old")
    assert legacy["id"] == "old@1" and legacy["history"] == "verified"
    assert not legacy["reusable"] and legacy["current"] == "review_required"
    assert review(root, CTX, goal())["reusable"]
    assert command("--rollback")["changed"]
    assert not command("--rollback")["changed"] and snapshot() == original


def test_migration_refuses_an_unrelated_index(root):
    wiki_root = root / "research-wiki"
    path = wiki_root / "graph/legacy-claims.json"
    original = b'{"notes":["do not modify"]}'
    path.write_bytes(original)
    for action in ({"apply": True}, {"rollback": True}):
        with pytest.raises(RuntimeError):
            wiki.migrate_claims(wiki_root, **action)
    assert path.read_bytes() == original


def test_candidate_handoff_cli_and_session_both_revalidate(root):
    row = goal()
    key = row.pop("wiki_goal")
    session = Session(root, "check-review")
    session.start(CTX["id"], row["id"], [CTX, row], max_steps=3)
    result = session.run(Replay([{"event_id": "draft", "reply": {
        "target": row["id"], "type": "proof_candidate", "detail": "synthetic candidate"}}]))
    assert result["status"] == "WAIT_REVIEW" and result["proof_verdict"] is None
    export = Path(result["handoff"])
    artifact = audit(root)
    original = json.loads(export.read_text(encoding="utf8"))
    assert original["audit_target"] == json.loads(artifact.read_text())["details"]["math_loop"]
    command = [sys.executable, "-B", wiki.__file__, "check_claim", str(root / "research-wiki"),
               key, "--handoff", str(export)]

    def cli(code):
        proc = subprocess.run(command, cwd=root, capture_output=True)
        assert proc.returncode == code, proc.stderr + proc.stdout
        return json.loads(proc.stdout)

    assert cli(0)["reusable"]
    report = session.link("review", row["id"], key)
    assert report["goals"][row["id"]]["wiki"]["reusable"] and report["proof_verdict"] is None
    original["audit_target"]["goal"]["scope"] = "other"
    invalid = root / "other.json"
    invalid.write_text(json.dumps(original))
    command[-1] = str(invalid)
    assert not cli(2)["reusable"]
    command[-1] = str(export)
    (artifact.parent / "traces/direct.md").write_text("withdrawn")
    assert not cli(1)["reusable"]
    latest = Session(root, "check-review").status()
    assert not latest["goals"][row["id"]]["wiki"]["reusable"]
    assert latest["proof_verdict"] is None
