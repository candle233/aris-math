"""Regression scenarios K2–K10 and P1 from the ARIS-Math review."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tools.math_rag import SCHEMA_VERSION, KnowledgeStore, schema

ROOT = Path(__file__).resolve().parents[1]
OLD = r"""\begin{theorem}[Convergence]\label{thm:pt}
Suppose $f_n$ converges pointwise to $f$ on $K$. Then the limit is unique.
\end{theorem}
\begin{proof}[Proof of Theorem~\ref{thm:pt}]By uniqueness.\end{proof}
"""
INSERT = r"\begin{theorem}[Inserted]\label{thm:new}If x is convex, then x is convex.\end{theorem}" + "\n"


def _source(tmp_path: Path, text: str = OLD) -> Path:
    path = tmp_path / "source.tex"
    path.write_text(text, encoding="utf-8")
    return path


def test_history_survives_insertion_reopen_and_hash_validation(tmp_path: Path) -> None:
    source, db = _source(tmp_path), tmp_path / "kb.db"
    with KnowledgeStore(db) as store:
        store.ingest(source, doc_id="N", edition="first")
        hit = store.search("Convergence", obj_types=["theorem"])["hits"][0]
        oid, pin = hit["id"], hit["reference"]
        assert pin == f"N@1/{oid}#{hit['content_sha256']}"
        store.verify_source(pin, mark_checked=True)
        source.write_text(INSERT + OLD, encoding="utf-8")
        for stale in (
            store.get(oid), store.verify_source(pin), store.packet(pin),
            store.search("Convergence", obj_types=["theorem"])["hits"][0],
            store.check_assumptions(oid, {}),
        ):
            assert stale["verification"]["source_checked_historically"]
            assert not stale["verification"]["source_current"]
            assert not stale["verification"]["source_checked"]
        assert store.audit()["unverified_source_objects"] == 2
        with pytest.raises(ValueError, match="update=True"):
            store.ingest(source, doc_id="N")
        assert store.ingest(source, doc_id="N", update=True, edition="second")["revision"] == 2

    with KnowledgeStore(db, read_only=True) as store:
        old = store.get(pin, include_source_page=True)
        assert old["id"] == oid and old["source"]["label"] == "thm:pt"
        assert old["source"]["edition"] == "first" and old["source"]["revision"] == 1
        assert old["source"]["current_revision"] == 2
        assert "thm:new" not in old["source_pages"][0]["text"]
        assert store.get(oid)["source"]["label"] == "thm:pt"
        assert store.verify_source(pin)["excerpt_in_stored_snapshot"]
        assert store.packet(pin)["reference"] == pin
        assert {node["id"] for node in store.graph(pin)["nodes"]} == {oid, *old["proof_refs"]}
        assert store.stats()["objects_count"] == 3
        assert store.stats()["archived_revisions_count"] == 1
        assert store.stats()["edges_count"] == 1
        current = store.search("", obj_types=["theorem"])["hits"]
        assert len(current) == 2
        assert all(h["source"]["revision"] == 2 and h["id"] != oid for h in current)
        assert all(not h["verification"]["source_checked_historically"] for h in current)
        pt = next(h for h in current if h["source"]["label"] == "thm:pt")
        assert pt["proof_refs"] and not set(pt["proof_refs"]) & set(old["proof_refs"])
        assert store.verify_source(pt["reference"])["status"] == "VERIFIED_EXACT"
        for bad in (pin.replace("N@1/", "N@2/"), pin.replace("N@1/", "Z@1/"), pin[:-2] + "XX"):
            with pytest.raises(ValueError, match="mismatch"):
                store.get(bad)
        with pytest.raises(KeyError, match="revision"):
            store.get(oid, revision=5)
        with pytest.raises(KeyError, match="revision"):
            store.get("N-THM-0001@r3")
        with pytest.raises(ValueError, match="hash"):
            store.get(oid, content_sha256="0000")


def test_pdf_cap_change_and_repeated_reports_match_persisted_coverage(tmp_path: Path, monkeypatch) -> None:
    pymupdf = pytest.importorskip("pymupdf")
    source, db = tmp_path / "notes.pdf", tmp_path / "kb.db"
    with pymupdf.open() as pdf:
        for i in range(1, 4):
            pdf.new_page().insert_text((72, 72), f"Theorem {i}.\nAssume f is convex. Then result {i} holds.")
        pdf.save(str(source))
    with KnowledgeStore(db) as store:
        capped = store.ingest(source, doc_id="B", max_pages=1)
        assert capped["truncated"] and capped["pages_parsed"] == 1
        old = store.search("")["hits"][0]
        assert not store.verify_source(old["id"], mark_checked=True)["verification"]["source_checked"]
        full = store.ingest(source, doc_id="B")
        assert full["status"] == "updated" and full["revision"] == 2
        assert not full["truncated"] and full["pages_parsed"] == 3
        assert store.stats()["pages_count"] == full["pages_parsed"] == full["objects_count"]
        assert store.get(old["reference"])["source_status"] == "SUPERSEDED_REVISION"
        assert store.get(old["reference"])["source"]["truncated_document"]
        repeat = store.ingest(source, doc_id="B")
        assert repeat == {**full, "status": "unchanged"}
        changed = store.ingest(source, doc_id="B", parser="pymupdf")
        assert changed["revision"] == 3 and changed["extraction"]["requested_parser"] == "pymupdf"
        monkeypatch.setattr(schema, "PARSER_VERSION", "next")
        assert store.ingest(source, doc_id="B", parser="pymupdf")["revision"] == 4
        assert store.ingest(source, doc_id="B", parser="pymupdf", max_pages=5)["revision"] == 5
        with pytest.raises(ValueError, match="positive"):
            store.ingest(source, max_pages=0)
        assert len(store.search("convex")["hits"]) == 3
        with store._conn:
            store._conn.execute("DELETE FROM pages WHERE pdf_page=2")
        repaired = store.ingest(source, doc_id="B", parser="pymupdf", max_pages=5)
        assert repaired["status"] == "updated"
        assert store.stats()["pages_count"] == repaired["pages_parsed"] == 3


@pytest.mark.parametrize("field,expr", [
    ("original_text", "original_text || ' changed tail'"),
    ("number", "'99'"), ("line_start", "200"), ("label", "'other:label'"),
])
def test_integrity_checks_full_text_and_anchor(tmp_path: Path, field: str, expr: str) -> None:
    text = OLD.replace("the limit", ("very " * 50) + "the limit")
    source = _source(tmp_path, text)
    with KnowledgeStore(tmp_path / "kb.db") as store:
        store.ingest(source, doc_id="N")
        oid = "N-THM-0001"
        assert store.verify_source(oid, mark_checked=True)["status"] == "VERIFIED_EXACT"
        with store._conn:
            store._conn.execute(f"UPDATE objects SET {field}={expr} WHERE id=?", (oid,))
        check = store.verify_source(oid, mark_checked=True)
        assert check["status"] == "EXCERPT_MISMATCH"
        assert not check["verification"]["source_checked"]
        assert check["verification"]["source_checked_historically"]


def test_matching_prefix_is_not_an_exact_theorem(tmp_path: Path, monkeypatch) -> None:
    from tools.math_rag import store as backend
    original = backend.parse_document

    def clipped(*args, **kwargs):
        doc, pages, objects, edges = original(*args, **kwargs)
        objects[0].original_text = objects[0].original_text[:200]
        return doc, pages, objects, edges

    source = _source(tmp_path, OLD.replace("the limit", "very " * 60 + "the limit"))
    monkeypatch.setattr(backend, "parse_document", clipped)
    with KnowledgeStore(tmp_path / "kb.db") as store:
        store.ingest(source, doc_id="N")
        result = store.verify_source("N-THM-0001", mark_checked=True)
        assert result["status"] == "EXCERPT_MISMATCH"
        assert not result["verification"]["source_checked_historically"]


def test_ingest_failure_rolls_back_old_index_and_pages(tmp_path: Path) -> None:
    source, db = _source(tmp_path), tmp_path / "kb.db"
    with KnowledgeStore(db) as store:
        store.ingest(source, doc_id="N")
        old = store.search("Convergence")["hits"][0]

        def fail(_):
            raise ValueError("bad embedding")

        store.embed_fn = fail
        source.write_text(INSERT + OLD, encoding="utf-8")
        with pytest.raises(ValueError, match="bad embedding"):
            store.ingest(source, doc_id="N", update=True)
        store.embed_fn = None
        assert store.search("Convergence")["hits"][0]["reference"] == old["reference"]
        assert store.stats()["documents"][0]["revision"] == 1
        assert store._conn.execute("SELECT COUNT(*) FROM archived_documents").fetchone()[0] == 0
        assert store.ingest(source, doc_id="N", update=True)["revision"] == 2


def test_legacy_migration_keeps_available_snapshot_and_requires_recheck(tmp_path: Path) -> None:
    source, db = _source(tmp_path), tmp_path / "kb.db"
    with KnowledgeStore(db) as store:
        store.ingest(source, doc_id="N")
        old = store.search("Convergence")["hits"][0]
        store.verify_source(old["id"], mark_checked=True)
    # Recreate the v1 layout without losing the original rows.
    with sqlite3.connect(db) as conn:
        conn.executescript("""
            DROP TABLE archived_pages;
            DROP TABLE archived_documents;
            ALTER TABLE objects DROP COLUMN anchor_sha256;
            ALTER TABLE objects DROP COLUMN conditions_json;
            ALTER TABLE documents DROP COLUMN extraction_json;
            UPDATE kb_meta SET value='1' WHERE key='schema_version';
        """)
    conn.close()
    with KnowledgeStore(db, read_only=True) as store:
        assert store.stats()["schema_version"] == 1
        assert store.get(old["id"])["source_status"] == "LEGACY_REINGEST_REQUIRED"
        assert not store.get(old["id"])["verification"]["source_checked"]
    with KnowledgeStore(db) as store:
        assert store.stats()["schema_version"] == SCHEMA_VERSION
        assert store.ingest(source, doc_id="N")["revision"] == 2
        assert store.get(old["reference"])["verification"]["source_checked_historically"]
        assert store.stats()["objects_count"] == 2


def _check(tmp_path, statement, model):
    source = _source(tmp_path, r"\begin{theorem}\label{t:test}" + statement + r"\end{theorem}")
    with KnowledgeStore(tmp_path / "kb.db") as store:
        store.ingest(source, doc_id="N", update=True)
        hit = store.search("")["hits"][0]
        return store.check_assumptions(hit["reference"], model)


def test_direction_requires_same_sequence_limit_and_domain(tmp_path: Path) -> None:
    statement = r"Suppose $f_n$ converges pointwise to $f$ on $K$. Then the limit is unique."
    fact = {"status": True, "subject": "f_n", "limit": "f", "scope": "K"}
    aligned = _check(tmp_path, statement, {"uniform_convergence": fact})
    assert aligned["satisfied"] == ["pointwise_convergence"] and not aligned["conflicts"]
    assert aligned["inferences"][0]["from"] == "uniform_convergence"
    assert aligned["proof_verdict"] is None
    for equivalent in (
        r"If $f_n$ converges to $f$ pointwise on $K$, then the limit is unique.",
        r"若 $f_n$ 在 $K$ 上逐点收敛到 $f$，则极限唯一。",
    ):
        assert _check(tmp_path, equivalent, {"uniform_convergence": fact})["satisfied"] == ["pointwise_convergence"]
    for mismatch in (True, {**fact, "scope": "L"}, {**fact, "limit": "g"}, {**fact, "subject": "g_n"}):
        result = _check(tmp_path, statement, {"uniform_convergence": mismatch})
        assert result["verdict"] == "MANUAL_CHECK_REQUIRED"
        assert not result["satisfied"] and not result["conflicts"]
    converse = _check(tmp_path, statement.replace("pointwise", "uniformly"), {"pointwise_convergence": fact})
    assert converse["missing_obligations"] == ["uniform_convergence"]
    assert not converse["conflicts"]
    local = _check(tmp_path, "Assume M is a local martingale on T. Then the limit exists.",
                   {"strict_local_martingale": {"status": True, "subject": "M", "scope": "T"}})
    assert local["satisfied"] == ["local_martingale"] and not local["conflicts"]


def test_polarity_roles_offsets_and_mixed_subjects(tmp_path: Path) -> None:
    condition = "If f is strongly convex, then f is strictly convex."
    result = _check(tmp_path, condition, {"strongly_convex": True})
    assert result["satisfied"] == ["strongly_convex"]
    assert not result["missing_obligations"]
    assert [c["role"] for c in result["conditions"]] == ["premise", "conclusion"]
    for condition in (
        "Suppose f is not convex. Then g is convex.", "若 f 不是凸函数，则 g 是凸函数。",
        "If f isn't convex, then g is convex.",
    ):
        result = _check(tmp_path, condition, {"convex": True})
        assert result["verdict"] == "INAPPLICABLE"
        premise = result["conditions"][0]
        assert premise["subject"] == "f" and premise["polarity"] == "negative"
        assert (r"\label{t:test}" + condition)[premise["start"]:premise["end"]] == premise["text"]
    result = _check(tmp_path, "If f is convex or differentiable, then A.", {"convex": True})
    assert result["verdict"] == "MANUAL_CHECK_REQUIRED"
    result = _check(tmp_path, "If f is convex and g is convex, then A.", {"convex": True})
    assert result["verdict"] == "MANUAL_CHECK_REQUIRED"


def test_proof_target_is_distinct_from_body_dependencies(tmp_path: Path) -> None:
    path = _source(tmp_path, r"""
\begin{lemma}\label{lem:a}A.\end{lemma}
\begin{theorem}\label{thm:b}B.\end{theorem}
\begin{proof}[Proof of Theorem~\ref{thm:b}]By Lemma~\ref{lem:a}.\end{proof}
\begin{proof}By Lemma~\ref{lem:a}.\end{proof}
""")
    with KnowledgeStore(tmp_path / "kb.db") as store:
        store.ingest(path, doc_id="N")
        assert not store.get("N-LEM-0001")["proof_refs"]
        assert store.get("N-THM-0002")["proof_refs"] == ["N-PRF-0003"]
        assert store.get("N-PRF-0003")["dependencies"] == ["N-LEM-0001"]
        assert store.audit()["issues"][0]["code"] == "ORPHAN_PROOF"
        path = tmp_path / "notes.md"
        path.write_text("Lemma 1.1. A.\nTheorem 1.2. B.\nProof of Theorem 1.2. By Lemma 1.1.\n", encoding="utf-8")
        store.ingest(path, doc_id="M")
        assert not store.get("M-LEM-0001")["proof_refs"]
        assert store.get("M-THM-0002")["proof_refs"] == ["M-PRF-0003"]


def test_cli_mcp_round_trip_historical_pin(tmp_path: Path) -> None:
    source, db = _source(tmp_path), tmp_path / "kb.db"
    with KnowledgeStore(db) as store:
        store.ingest(source, doc_id="N")
        old = store.search("Convergence", obj_types=["theorem"])["hits"][0]
        source.write_text(INSERT + OLD, encoding="utf-8")
        store.ingest(source, doc_id="N", update=True)
    cli = ROOT / "tools/math_rag/cli.py"
    out = subprocess.check_output([sys.executable, str(cli), "--db", str(db), "get", old["reference"]], text=True)
    assert json.loads(out)["source"]["label"] == "thm:pt"
    spec = importlib.util.spec_from_file_location("rag", ROOT / "mcp-servers/math-rag/server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    reply = mod.handle_tool_call("kb_check_assumptions", {
        "db_path": str(db), "object_id": old["reference"], "model_context": {"uniform_convergence": True}
    }, 1)
    assert not reply["result"]["isError"]
    data = json.loads(reply["result"]["content"][0]["text"])
    assert data["verdict"] == "MANUAL_CHECK_REQUIRED"
    assert data["source"]["revision"] == 1 and data["source_status"] == "SOURCE_MODIFIED_STALE"
