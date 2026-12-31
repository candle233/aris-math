"""Fresh-process acceptance tests for the shared W7 / Wiki proof ledger."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from tools import research_wiki as wiki


@pytest.fixture
def root(tmp_path):
    wiki.init_wiki(tmp_path)
    return tmp_path


def review(root, slug, routes=None, *, status="verified", version=1, scope="compact K", statement=None):
    run = root / "prompts" / f"{slug}-{version}"
    run.mkdir(parents=True, exist_ok=True)
    target = f"{slug}@{version}"
    receipt = run / "review.json"
    data = dict(target=target, scope=scope, statement=statement or slug, status=status)
    if status == "refuted":
        data["counterexample"] = "counterexample.md"
        (run / "counterexample.md").write_text("h sin(t/h) tends to 0 but derivative at 0 is 1")
    else:
        data["routes"] = []
        for name, needs in (routes or {"direct": []}).items():
            (run / f"{name}.md").write_text("synthetic review of " + name)
            data["routes"].append(dict(name=name, needs=needs, trace=f"{name}.md"))
    receipt.write_text(json.dumps(data), encoding="utf-8")
    wiki.add_claim(root, slug, slug, status=status, statement=data["statement"], scope=scope,
                   version=version, provenance=str(receipt), update_on_exist=True)
    return run


def fresh(root, goal, *args, code=0):
    cmd = [sys.executable, wiki.__file__, "check_claim", str(root), goal, *args]
    proc = subprocess.run(cmd, cwd=root.parent, capture_output=True, text=True)
    assert proc.returncode == code, proc.stdout + proc.stderr
    return json.loads(proc.stdout)


@pytest.mark.parametrize("status", ["verified", "refuted"])
def test_unbound_status_is_never_written(root, status):
    with pytest.raises(RuntimeError):
        wiki.add_claim(root, "t", "T", status=status)
    assert not (root / "claims/t.md").exists()
    assert not (root / "graph/claims.jsonl").exists()


@pytest.mark.parametrize("field,value", [
    ("statement", "stronger"), ("scope", "other domain"), ("target", "t@2"),
    ("status", "unproven"), ("routes", []),
    ("routes", [{"name": "gap", "needs": [], "trace": "missing"}]),
    ("routes", [{"name": "gap", "needs": ["a@2"], "trace": "direct.md"}]),
])
def test_mismatched_receipts_rejected_atomically(root, field, value):
    run = review(root, "t")
    before = (root / "graph/claims.jsonl").read_bytes()
    receipt = json.loads((run / "review.json").read_text())
    receipt[field] = value
    bad = run / "bad.json"
    bad.write_text(json.dumps(receipt))
    with pytest.raises(RuntimeError):
        wiki.add_claim(root, "t", "T", status="verified", statement="t", provenance=str(bad),
                       scope="compact K", update_on_exist=True)
    assert (root / "graph/claims.jsonl").read_bytes() == before
    assert wiki.check_claim(root, "t")["reusable"]


def test_fresh_session_uses_only_the_surviving_reviewed_route(root):
    review(root, "stable")
    review(root, "consistent")
    alt = review(root, "alternate")
    review(root, "headline", {"estimate": ["stable@1", "consistent@1"], "direct": ["alternate@1"]})
    review(root, "corollary", {"substitute": ["headline@1"]})
    wiki.add_claim(root, "consistent", "consistency", status="retracted", update_on_exist=True)
    result = fresh(root, "headline@1")
    assert result["history"] == "verified" and result["reusable"]
    failed, valid = result["routes"]
    assert failed["unresolved"] == {"consistent@1": "retracted"}
    assert valid["reusable"] and result["witness"] == valid["id"]
    assert result["premises"]["consistent@1"]["sources"][0]["stage"] == "withdrawn"
    assert result["premises"]["alternate@1"]["sources"][0]["trace"].endswith("direct.md")
    assert fresh(root, "corollary")["reusable"]
    # A later change outside the Wiki needs no manual --changed flag.
    (alt / "direct.md").write_text("different content")
    blocked = fresh(root, "corollary", code=1)
    assert not blocked["reusable"] and not blocked["counterexamples"]
    assert blocked["premises"]["alternate@1"]["sources"][0]["error"] == "trace changed"
    wiki.rebuild_index(root)
    wiki.rebuild_query_pack(root)
    for output in ("index.md", "query_pack.md"):
        text = (root / output).read_text(encoding="utf-8")
        assert "headline@1 · review required" in text
        assert "headline [verified]" not in text


def test_counterexample_is_not_inherited_by_a_repaired_goal_or_dependents(root):
    review(root, "t", status="refuted", scope="smooth", statement="derivative convergence")
    assert wiki.check_claim(root, "t")["counterexamples"]
    review(root, "u", {"via-t": ["t@1"]})
    assert not wiki.check_claim(root, "u")["counterexamples"]
    with pytest.raises(RuntimeError, match="increment"):
        wiki.add_claim(root, "t", "t", statement="another theorem", update_on_exist=True)
    wiki.add_claim(root, "t", "T2", status="unproven", scope="stability and approximation",
                   statement="derivative convergence", version=2, update_on_exist=True)
    repaired = fresh(root, "t", code=1)
    assert repaired["id"] == "t@2" and repaired["derived_from"] == ["t@1"]
    assert repaired["history"] == "unproven" and not repaired["counterexamples"]
    assert wiki.check_claim(root, "t@1")["history"] == "refuted"
    assert wiki.check_claim(root, "u")["routes"][0]["unresolved"]["t@1"] == "superseded by t@2"


def test_cycle_cannot_supply_its_own_review(root):
    wiki.add_claim(root, "a", "a", statement="a", scope="compact K")
    review(root, "b", {"from-a": ["a@1"]})
    review(root, "a", {"from-b": ["b@1"]})
    result = fresh(root, "a", code=1)
    assert result["cycle_example"] and not result["reusable"]
    review(root, "a", {"from-b": ["b@1"], "independent": []})
    assert fresh(root, "b")["reusable"]
    cycle, independent = wiki.check_claim(root, "a")["routes"]
    assert not cycle["reusable"] and independent["reusable"]
    assert not fresh(root, "b", "--changed", "a@1", code=1)["reusable"]


def test_scope_changes_and_page_edits_require_rechecking(root):
    review(root, "compact", scope="common modulus, compact image, fixed parameters")
    assert not fresh(root, "compact", "--scope", "all parameters", code=1)["reusable"]
    assert not fresh(root, "compact", "--statement", "training gradient", code=1)["reusable"]
    (root / "claims/compact.md").write_text("modified goal")
    assert not wiki.check_claim(root, "compact")["reusable"]


def test_manual_edges_cannot_bypass_audited_dependencies(root):
    review(root, "t")
    wiki.add_edge(root, "claim:t", "claim:x", "depends_on")
    assert not wiki.check_claim(root, "t")["reusable"]


def test_legacy_status_and_missing_version_fail_closed(root):
    (root / "claims/old.md").write_text("---\nstatus: verified\n---\n")
    wiki.rebuild_index(root)
    assert "review required" in (root / "index.md").read_text(encoding="utf-8")
    assert not fresh(root, "old@1", code=2)["reusable"]


def test_review_replay_is_idempotent_and_cannot_resign_a_changed_trace(root):
    run = review(root, "a")
    ledger = root / "graph/claims.jsonl"
    ids = [json.loads(line)["id"] for line in ledger.read_text().splitlines()]
    review(root, "a")
    assert [json.loads(line)["id"] for line in ledger.read_text().splitlines()] == ids
    (run / "direct.md").write_text("changed")
    with pytest.raises(RuntimeError, match="new review"):
        wiki.add_claim(root, "a", "a", statement="a", scope="compact K", status="verified",
                       provenance=str(run / "review.json"), update_on_exist=True)


def test_lost_counterexample_requires_review_without_rewriting_history(root):
    run = review(root, "bad", status="refuted")
    (run / "counterexample.md").unlink()
    result = wiki.check_claim(root, "bad")
    assert result["history"] == "refuted"
    assert result["current"] == "review_required" and not result["counterexamples"]


def test_withdrawn_review_cannot_be_replayed(root):
    review(root, "a")
    wiki.add_claim(root, "a", "a", status="retracted", update_on_exist=True)
    with pytest.raises(RuntimeError, match="withdrawn"):
        review(root, "a")
    assert not wiki.check_claim(root, "a")["reusable"]


def test_corrected_claim_retains_open_obligations_until_its_own_review(root):
    review(root, "t", status="refuted", scope="smooth", statement="derivative convergence")
    for lemma in ("stability", "consistency"):
        wiki.add_claim(root, lemma, lemma, statement=lemma, scope="compact K", status="unproven")
    wiki.add_claim(root, "t", "corrected", status="unproven", version=2, statement="derivative convergence",
                   scope="compact K", depends_on=["stability", "consistency"], update_on_exist=True)
    assert wiki.check_claim(root, "t")["obligations"] == ["stability@1", "consistency@1"]
    review(root, "stability")
    review(root, "consistency")
    assert not wiki.check_claim(root, "t")["reusable"]
    review(root, "t", {"combine": ["stability@1", "consistency@1"]},
           version=2, statement="derivative convergence")
    result = fresh(root, "t@2")
    assert result["obligations"] == [] and result["reusable"]
    assert wiki.check_claim(root, "t@1")["history"] == "refuted"


def test_unnamed_chinese_draft_retains_its_wiki_slug(root):
    page = wiki.add_claim(root, "", "紧集上的一致收敛")
    assert "紧集" in page.stem
    assert not wiki.check_claim(root, page.stem)["reusable"]


def test_cli_rejects_incomplete_review_and_exposes_shared_snapshot(root):
    args = [sys.executable, wiki.__file__, "add_claim", str(root), "--slug", "a",
            "--name", "a", "--status", "verified"]
    bad = subprocess.run(args, text=True, capture_output=True)
    assert bad.returncode == 2 and "review receipt" in bad.stderr and "Traceback" not in bad.stderr
    run = review(root, "a")
    good = subprocess.run(args + ["--scope", "compact K", "--statement", "a",
                                  "--provenance", str(run / "review.json"), "--update-on-exist"],
                          text=True, capture_output=True)
    assert good.returncode == 0, good.stderr
    inspector = Path(wiki.__file__).resolve().parents[1] / "skills/aris-analysis/scripts/routes.py"
    snapshot = subprocess.check_output([sys.executable, inspector, root / "graph/claims.jsonl",
                                        "WIKI@1", "a@1"], text=True)
    assert json.loads(snapshot)["snapshot_witness"] == fresh(root, "a")["witness"]
