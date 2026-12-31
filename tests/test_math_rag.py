"""Comprehensive tests for tools/math_rag, mcp-servers/math-rag, and plugins/aris-knowledge."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tools.math_rag import KnowledgeStore, STORE_ROLE, StoreSeparationError

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI_SCRIPT = REPO_ROOT / "tools" / "math_rag" / "cli.py"
MCP_SERVER = REPO_ROOT / "mcp-servers" / "math-rag" / "server.py"
PLUGIN_ROOT = REPO_ROOT / "plugins" / "aris-knowledge"


SAMPLE_TEX = r"""
\documentclass{article}
\title{Martingale Theory and Differentiable Optimization}
\author{A. Researcher \and B. Theorist}
\newtheorem{thm}{Theorem}[section]
\newtheorem{lem}[thm]{Lemma}
\newtheorem{defn}[thm]{Definition}
\newtheorem{assump}[thm]{Assumption}
\newtheorem{cex}[thm]{Counterexample}
\newtheorem{rmk}[thm]{Remark}
\begin{document}
\chapter{Stochastic Analysis}

\begin{defn}[Stopping Time]\label{def:stopping}
Let $(\Omega, \mathcal{F}, (\mathcal{F}_n)_{n \ge 0}, \mathbb{P})$ be a discrete-time filtered probability space.
A random variable $\tau : \Omega \to \mathbb{N} \cup \{\infty\}$ is a stopping time if $\{\tau \le n\} \in \mathcal{F}_n$ for all $n \ge 0$.
\end{defn}

\begin{assump}[Bounded Stopping Time]\label{asm:bounded}
Assume that the stopping time $\tau$ is bounded: there exists $N \in \mathbb{N}$ such that $\tau \le N$ almost surely.
\end{assump}

\begin{lem}[Stopped Martingale Property]\label{lem:stopped}
Under Definition~\ref{def:stopping} and Assumption~\ref{asm:bounded}, if $(M_n)_{n=0,1,\dots}$ is an integrable discrete-time martingale, then the stopped process $M_{n \wedge \tau}$ is a martingale.
\end{lem}

\begin{thm}[Optional Stopping Theorem]\label{thm:ost}
Let $(M_n)_{n=0,1,\dots}$ be an integrable discrete-time martingale adapted to a filtration $(\mathcal{F}_n)$ and let $\tau$ be a bounded stopping time satisfying Assumption~\ref{asm:bounded}.
By Lemma~\ref{lem:stopped}, we have $\mathbb{E}[M_\tau] = \mathbb{E}[M_0]$.
\end{thm}

\begin{proof}[Proof of Theorem~\ref{thm:ost}]
Since $\tau \le N$ almost surely, telescoping increments over $n=0,\dots,N-1$ and applying Lemma~\ref{lem:stopped} yields $\mathbb{E}[M_\tau] = \mathbb{E}[M_0]$.
\end{proof}

\begin{rmk}[Discrete vs Continuous]
Theorem~\ref{thm:ost} applies directly only to discrete-time bounded stopping times.
\end{rmk}

\begin{cex}[Unbounded Stopping Time Failure]\label{cex:rw}
Consider a simple symmetric random walk $M_n$ starting at $0$ and let $\tau = \inf\{n : M_n = 1\}$.
Then $\tau$ is an unbounded stopping time violating Assumption~\ref{asm:bounded}, and $\mathbb{E}[M_\tau] = 1 \neq 0 = \mathbb{E}[M_0]$.
\end{cex}

\begin{thm}[Continuous-Time Uniformly Integrable Optional Stopping]\label{thm:ost-cont}
Let $(M_t)_{t \ge 0}$ be a continuous-time uniformly integrable martingale with respect to a filtration $(\mathcal{F}_t)$ and let $\tau$ be an unbounded stopping time.
Then $\mathbb{E}[M_\tau] = \mathbb{E}[M_0]$.
\end{thm}

\begin{thm}[Pointwise Error Bound]\label{thm:pointwise}
For all $\theta \in K$, there exists $C_\theta \ge 0$ such that for all $h \in H$, $e_h(\theta) \le C_\theta h$.
\end{thm}
\end{document}
"""


def _load_mcp_module():
    spec = importlib.util.spec_from_file_location("math_rag_mcp", MCP_SERVER)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_latex_ingest_dependency_graph_and_bilingual_formula_search(tmp_path: Path) -> None:
    tex = tmp_path / "stochastics.tex"
    tex.write_text(SAMPLE_TEX, encoding="utf-8")
    db = tmp_path / "math_kb.sqlite"

    with KnowledgeStore(db) as store:
        res = store.ingest(tex, doc_id="BOOK-001", domains=["probability", "mathematical_finance"])
        assert res["status"] == "ingested"
        assert res["truncated"] is False
        assert res["objects_count"] == 9
        assert res["edges_count"] >= 5

        # Idempotent re-ingest without changes
        res2 = store.ingest(tex, doc_id="BOOK-001", domains=["probability", "mathematical_finance"])
        assert res2["status"] == "unchanged"

        # Cross-language Chinese query retrieves English Optional Stopping Theorem
        zh_hits = store.search("可选停时定理 鞅 停时", obj_types=["theorem"])
        assert zh_hits["total_hits"] >= 1
        top = zh_hits["hits"][0]
        assert "Optional Stopping" in top["title"]
        assert top["proof_verdict"] is None
        assert top["verification"]["source_checked"] is False

        # Formula search with renamed variables matches \mathbb{E}[M_\tau] = \mathbb{E}[M_0]
        f_hits = store.search(
            "expectation stopping",
            obj_types=["theorem"],
            formula=r"\mathbb{E}[X_\tau] = \mathbb{E}[X_0]",
        )
        assert f_hits["hits"]
        assert f_hits["hits"][0]["score"]["formula"] > 0.5

        # Domain/predicate filter separates continuous-time from discrete-time versions
        cont_hits = store.search(
            "Optional Stopping Theorem",
            obj_types=["theorem"],
            required_assumptions=["continuous_time", "uniformly_integrable"],
            exclude_assumptions=["discrete_time"],
        )
        assert len(cont_hits["hits"]) == 1
        assert "Continuous-Time" in cont_hits["hits"][0]["title"]

        # Dependency graph links theorem -> lemma/assumption and proof/remark/counterexample
        discrete_ost = [
            h for h in zh_hits["hits"] if h["source"]["label"] == "thm:ost"
        ][0]
        assert len(discrete_ost["proof_refs"]) == 1
        g = store.graph(discrete_ost["id"], depth=2, direction="both")
        edge_types = {e["edge_type"] for e in g["edges"]}
        assert "proves" in edge_types
        assert "references" in edge_types or "depends_on" in edge_types
        assert "boundary_for" in edge_types


def test_optional_stopping_assumption_check_and_quantifier_mismatch(tmp_path: Path) -> None:
    tex = tmp_path / "stochastics.tex"
    tex.write_text(SAMPLE_TEX, encoding="utf-8")
    db = tmp_path / "math_kb.sqlite"

    with KnowledgeStore(db) as store:
        store.ingest(tex, doc_id="BOOK-001", domains=["probability", "mathematical_finance"])
        hits = store.search("Optional Stopping Theorem", obj_types=["theorem"])
        discrete_ost = [h for h in hits["hits"] if h["source"]["label"] == "thm:ost"][0]

        # Exact scenario from design doc §6: continuous time + unbounded stopping time + UI unproved
        chk = store.check_assumptions(
            discrete_ost["id"],
            {
                "martingale": "satisfied",
                "stopping_time": "satisfied",
                "bounded_stopping_time": "unsatisfied",
                "uniformly_integrable": "unproved",
                "time_domain": "continuous_time",
            },
        )
        assert chk["verdict"] == "INAPPLICABLE"
        assert chk["proof_verdict"] is None
        conflict_preds = {c["predicate"] for c in chk["conflicts"]}
        assert "bounded_stopping_time" in conflict_preds
        assert "discrete_time" in conflict_preds
        assert "uniformly_integrable" in chk["missing_obligations"]
        assert chk["recommended_queries"]

        # Continuous-time version with UI still unproved -> CONDITIONAL_MISSING_OBLIGATIONS (not INAPPLICABLE)
        cont_ost = [h for h in hits["hits"] if h["source"]["label"] == "thm:ost-cont"][0]
        chk_cont = store.check_assumptions(
            cont_ost["id"],
            {
                "martingale": "satisfied",
                "stopping_time": "satisfied",
                "unbounded_stopping_time": "satisfied",
                "filtration": "satisfied",
                "uniformly_integrable": "unproved",
                "time_domain": "continuous_time",
            },
        )
        assert chk_cont["verdict"] == "CONDITIONAL_MISSING_OBLIGATIONS"
        assert "uniformly_integrable" in chk_cont["missing_obligations"]
        assert not chk_cont["conflicts"]

        # Quantifier order swap guard: ∀θ ∃C_θ cannot justify ∃C ∀θ
        pw = [h for h in store.search("Pointwise Error Bound")["hits"] if h["source"]["label"] == "thm:pointwise"][0]
        assert pw["quantifiers"][:2] == ["forall", "exists"]
        q_chk = store.check_assumptions(
            pw["id"],
            {},
            target_quantifiers=["exists", "forall"],
        )
        assert q_chk["verdict"] == "INAPPLICABLE"
        assert q_chk["quantifier_mismatch"] is not None


def test_full_60_page_pdf_ingest_no_silent_truncation_and_source_verify(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf")
    pdf_path = tmp_path / "textbook_60p.pdf"
    doc = pymupdf.open()
    for pno in range(1, 61):
        page = doc.new_page()
        if pno == 58:
            text = (
                "Chapter 9 Appendix Proofs\n\n"
                "Theorem 9.12 (Deep Appendix Duality Theorem).\n"
                "Assume f is convex and Slater's condition holds on a Banach space.\n"
                "Then strong duality holds.\n\n"
                "Proof of Theorem 9.12.\n"
                "Apply Hahn-Banach separation in the appendix. Q.E.D.\n"
                "58"
            )
        else:
            text = f"Textbook body page {pno}.\nRegular discussion of convex analysis.\n{pno}"
        page.insert_text((72, 72), text)
    doc.save(str(pdf_path))
    doc.close()

    db = tmp_path / "kb.sqlite"
    with KnowledgeStore(db) as store:
        info = store.ingest(pdf_path, doc_id="TEXTBOOK-60", domains=["optimization"])
        assert info["page_count"] == 60
        assert info["pages_parsed"] == 60
        assert info["truncated"] is False

        hits = store.search("对偶 斯莱特 巴拿赫空间", obj_types=["theorem"])
        assert hits["hits"]
        thm = hits["hits"][0]
        assert thm["source"]["pdf_page"] == 58
        assert thm["source"]["printed_page"] == "58"
        assert len(thm["proof_refs"]) == 1

        # Verify source matches verbatim snapshot and file SHA-256
        ver = store.verify_source(thm["id"], mark_checked=True)
        assert ver["status"] == "VERIFIED_EXACT"
        assert ver["verification"]["source_checked"] is True
        assert ver["proof_verdict"] is None

        # Modifying the source file invalidates freshness
        pdf_path.write_bytes(pdf_path.read_bytes() + b"\n% modified")
        ver_stale = store.verify_source(thm["id"])
        assert ver_stale["status"] == "SOURCE_MODIFIED_STALE"

        # Progressive-disclosure packet respects byte budget while keeping predicates
        pkt = store.packet(thm["id"], max_bytes=2048)
        assert pkt["store_role"] == STORE_ROLE
        assert pkt["proof_verdict"] is None
        assert "slater_cq" in pkt["predicates"]
        assert pkt["packet_bytes"] <= 2048


def test_mineru_docling_and_markdown_adapters(tmp_path: Path) -> None:
    mineru_json = tmp_path / "book_content_list.json"
    mineru_json.write_text(
        json.dumps(
            [
                {"page_idx": 11, "type": "text", "text": "Theorem 4.2 (Girsanov Theorem). Let M be a martingale satisfying Novikov condition."},
                {"page_idx": 11, "type": "equation", "text": r"\frac{d\mathbb{Q}}{d\mathbb{P}} = \mathcal{E}(M)_T"},
            ]
        ),
        encoding="utf-8",
    )
    docling_json = tmp_path / "paper_docling.json"
    docling_json.write_text(
        json.dumps(
            {
                "name": "Implicit Diff Paper",
                "texts": [
                    {"text": "Lemma 2.1 (Sensitivity Bound). Suppose f is strongly convex and LICQ holds.", "prov": [{"page_no": 7}], "label": "text"},
                    {"text": r"\|I D_h - D\| \le \|I\|\|A^{-1}\|\|B + A R D\|", "prov": [{"page_no": 7}], "label": "formula"},
                ],
            }
        ),
        encoding="utf-8",
    )
    md_notes = tmp_path / "notes.md"
    md_notes.write_text(
        "---\ntitle: Convex Notes\ndomain: optimization\n---\n<!-- page: 3 -->\n> [!theorem] Theorem 1.1 (KKT Sufficiency)\n> Assume f is convex and differentiable. Then KKT implies global optimality.\n",
        encoding="utf-8",
    )

    db = tmp_path / "multi.sqlite"
    with KnowledgeStore(db) as store:
        r1 = store.ingest(mineru_json, doc_id="MINERU-1", domains=["mathematical_finance"])
        r2 = store.ingest(docling_json, doc_id="DOCLING-1", domains=["optimization"])
        r3 = store.ingest(md_notes, doc_id="NOTES-1")
        assert r1["parser_used"] == "mineru-content-list"
        assert r2["parser_used"] == "docling-json"
        assert r3["parser_used"] == "markdown-native"

        girs = store.search("吉尔萨诺夫 诺维科夫")
        assert girs["hits"] and girs["hits"][0]["source"]["pdf_page"] == 12
        sens = store.search("灵敏度", formula=r"\|I D_h - D\| \le \|I\|\|A^{-1}\|")
        assert sens["hits"] and sens["hits"][0]["source"]["pdf_page"] == 7
        kkt = store.search("KKT Sufficiency")
        assert kkt["hits"] and kkt["hits"][0]["source"]["pdf_page"] == 3


def test_strict_store_separation_rejects_internal_research_memory_db(tmp_path: Path) -> None:
    mem_db = tmp_path / "demo.sqlite"
    conn = sqlite3.connect(str(mem_db))
    conn.execute("CREATE TABLE nodes (id TEXT PRIMARY KEY, ctx TEXT, kind TEXT)")
    conn.execute("INSERT INTO nodes VALUES ('T@1', 'OPT@1', 'theorem')")
    conn.commit()
    conn.close()

    with pytest.raises(StoreSeparationError):
        KnowledgeStore(mem_db)


def test_cli_and_mcp_server_end_to_end(tmp_path: Path) -> None:
    tex = tmp_path / "sample.tex"
    tex.write_text(SAMPLE_TEX, encoding="utf-8")
    db = tmp_path / "cli_kb.sqlite"

    # CLI ingest + search
    p1 = subprocess.run(
        [sys.executable, str(CLI_SCRIPT), "--db", str(db), "ingest", str(tex), "--doc-id", "CLI-1", "--domains", "probability"],
        capture_output=True, text=True, check=False,
    )
    assert p1.returncode == 0, p1.stderr
    assert json.loads(p1.stdout)["objects_count"] == 9

    p2 = subprocess.run(
        [sys.executable, str(CLI_SCRIPT), "--db", str(db), "search", "Optional Stopping", "--types", "theorem"],
        capture_output=True, text=True, check=False,
    )
    assert p2.returncode == 0, p2.stderr
    srch = json.loads(p2.stdout)
    assert srch["total_hits"] >= 1
    oid = srch["hits"][0]["id"]

    # MCP server protocol handlers
    mod = _load_mcp_module()
    init_resp = mod.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_resp["result"]["serverInfo"]["name"] == "math-rag"

    list_resp = mod.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {"kb_ingest", "kb_search", "kb_get", "kb_packet", "kb_graph", "kb_check_assumptions", "kb_verify_source", "kb_stats", "kb_audit"} <= tool_names

    call_resp = mod.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "kb_verify_source", "arguments": {"db_path": str(db), "object_id": oid}},
        }
    )
    assert call_resp["result"]["isError"] is False
    payload = json.loads(call_resp["result"]["content"][0]["text"])
    assert payload["status"] == "VERIFIED_EXACT"


def test_aris_knowledge_plugin_structure_and_manifests() -> None:
    claude_m = json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    codex_m = json.loads((PLUGIN_ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert claude_m["name"] == "aris-knowledge"
    assert codex_m["name"] == "aris-knowledge"
    assert codex_m["skills"] == "./skills/"

    skills = sorted(p.parent.name for p in (PLUGIN_ROOT / "skills").glob("*/SKILL.md"))
    assert skills == ["knowledge-ingest", "knowledge-search", "knowledge-verify"]

    refs = sorted(p.name for p in (PLUGIN_ROOT / "references").glob("*.md"))
    assert refs == ["assumption-checklist.md", "parser-adapters.md", "schema-and-separation.md"]
