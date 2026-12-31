"""Tests for math_rag two-stage Top-K retrieval funnel and pluggable dense/sparse embeddings."""

from __future__ import annotations

import http.server
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

from tools.math_rag import KnowledgeStore, STORE_ROLE

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI_SCRIPT = REPO_ROOT / "tools" / "math_rag" / "cli.py"


def _build_large_tex(num_distractors: int = 1200) -> str:
    blocks = [
        r"\documentclass{article}",
        r"\title{Large Synthetic Mathematical Corpus}",
        r"\newtheorem{thm}{Theorem}[section]",
        r"\newtheorem{lem}[thm]{Lemma}",
        r"\begin{document}",
        r"\section{Targets}",
        (
            r"\begin{thm}[Optional Stopping Benchmark]\label{thm:target_ost}" "\n"
            r"Let $(M_t)_{t \ge 0}$ be a continuous-time uniformly integrable martingale adapted to $(\mathcal{F}_t)$ "
            r"and let $\tau$ be an unbounded stopping time. Then $\mathbb{E}[M_\tau] = \mathbb{E}[M_0]$." "\n"
            r"\end{thm}"
        ),
        (
            r"\begin{thm}[Monotone Operator Resolvent]\label{thm:target_monotone}" "\n"
            r"Assume $T$ is a maximal monotone operator on a Hilbert space $H$. "
            r"Then the resolvent $(I + \lambda T)^{-1}$ is firmly nonexpansive." "\n"
            r"\end{thm}"
        ),
        (
            r"\begin{lem}[Rare Two-Char Chinese Needle]\label{lem:target_zh2}" "\n"
            r"设泛函满足特定的谱隙估计，则迭代算子按指数速率收敛。" "\n"
            r"\end{lem}"
        ),
        r"\section{Distractors}",
    ]
    for i in range(num_distractors):
        blocks.append(
            f"\\begin{{thm}}[Routine Lemma {i}]\\label{{thm:dist_{i}}}\n"
            f"Let $x_{{{i}}}$ satisfy polynomial bound $x_{{{i}}}^2 + {i % 17} \\ge 0$ on $\\mathbb{{R}}^n$ "
            f"for finite-dimensional discrete-time index {i}.\n"
            f"\\end{{thm}}"
        )
    blocks.append(r"\end{document}")
    return "\n\n".join(blocks)


def test_top_k_funnel_avoids_full_table_scan_on_large_corpus(tmp_path: Path) -> None:
    tex = tmp_path / "large_corpus.tex"
    tex.write_text(_build_large_tex(1200), encoding="utf-8")
    db = tmp_path / "large_kb.sqlite"

    with KnowledgeStore(db) as store:
        info = store.ingest(tex, doc_id="LARGE-1", domains=["probability", "analysis"])
        assert info["objects_count"] > 1200

        # 1. Bilingual Chinese -> English search stays inside candidate_k shortlist
        t0 = time.perf_counter()
        res = store.search(
            "可选停时定理 一致可积 鞅",
            obj_types=["theorem"],
            required_assumptions=["continuous_time", "uniformly_integrable"],
            candidate_k=120,
            limit=5,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert res["retrieval_stats"]["funnel_mode"] == "prefilter_top_k"
        assert res["retrieval_stats"]["total_active_objects"] > 1200
        assert res["retrieval_stats"]["candidates_considered"] <= 120
        assert res["hits"] and res["hits"][0]["source"]["label"] == "thm:target_ost"
        assert res["hits"][0]["proof_verdict"] is None
        assert elapsed_ms < 2000.0

        # 2. Exact label lookup hits Stage-1 exact path without full scan
        lbl = store.search("thm:target_monotone", candidate_k=80, limit=5)
        assert lbl["retrieval_stats"]["candidates_considered"] <= 80
        assert lbl["hits"] and lbl["hits"][0]["source"]["label"] == "thm:target_monotone"

        # 3. Formula-driven recall hits formula_tokens FTS5 index
        fml = store.search(
            "stopping",
            formula=r"\mathbb{E}[X_\tau] = \mathbb{E}[X_0]",
            candidate_k=100,
            limit=5,
        )
        assert fml["retrieval_stats"]["candidates_considered"] <= 100
        assert any(h["source"]["label"] == "thm:target_ost" for h in fml["hits"])

        # 4. Short 2-char Chinese query ("谱隙") hits short-CJK fallback
        zh2 = store.search("谱隙", candidate_k=80, limit=5)
        assert zh2["retrieval_stats"]["candidates_considered"] <= 80
        assert zh2["hits"] and zh2["hits"][0]["source"]["label"] == "lem:target_zh2"

        # 5. Pure metadata-filter query (empty text) bounds scan to candidate_k
        meta = store.search("", obj_types=["lemma"], candidate_k=60, limit=5)
        assert meta["retrieval_stats"]["funnel_mode"] == "metadata_scan"
        assert meta["retrieval_stats"]["candidates_considered"] <= 60
        assert any(h["source"]["label"] == "lem:target_zh2" for h in meta["hits"])


def _toy_dense_embedder(text: str) -> list[float]:
    """Toy semantic embedder mapping cross-branch synonyms to the same dense coordinates."""
    low = text.lower()
    # Axis 0: variational inequality <-> maximal monotone operator <-> proximal resolvent
    a0 = float(any(k in low for k in ("variational", "monotone", "resolvent", "proximal", "firmly nonexpansive")))
    # Axis 1: martingale / stopping time
    a1 = float(any(k in low for k in ("martingale", "stopping", "filtration")))
    # Axis 2: polynomial / routine
    a2 = float(any(k in low for k in ("polynomial", "routine", "finite-dimensional")))
    # Small deterministic tie-breaker so zero vectors don't occur
    return [a0 + 0.01, a1 + 0.01, a2 + 0.01, 0.05]


def test_dense_embedder_reindex_and_http_endpoint(tmp_path: Path) -> None:
    tex = tmp_path / "mini.tex"
    tex.write_text(_build_large_tex(30), encoding="utf-8")
    db = tmp_path / "dense_kb.sqlite"

    # Ingest initially with default sparse vectors
    with KnowledgeStore(db) as store:
        store.ingest(tex, doc_id="MINI-1", domains=["analysis"])
        assert "builtin-bilingual-sparse-v1" in store.stats()["vector_embedders"]

    # Querying sparse DB with a dense embedder degrades gracefully (no crash, records mismatch)
    with KnowledgeStore(db, embed_fn=_toy_dense_embedder, embedder_name="toy-dense-v1", read_only=True) as store:
        degraded = store.search("monotone resolvent", limit=5)
        assert degraded["retrieval_stats"]["embedder"] == "toy-dense-v1"
        assert degraded["retrieval_stats"]["embedder_mismatch_count"] > 0
        assert degraded["hits"]

    # Reindex to dense vectors and query using a pure synonym with zero lexical overlap!
    with KnowledgeStore(db, embed_fn=_toy_dense_embedder, embedder_name="toy-dense-v1") as store:
        reidx = store.reindex_vectors()
        assert reidx["status"] == "reindexed"
        assert reidx["objects_reindexed"] > 30
        assert store.stats()["vector_embedders"] == {"toy-dense-v1": reidx["objects_reindexed"]}

        # "variational proximal" does NOT appear lexically in thm:target_monotone, yet dense cosine ranks it #1
        sem = store.search("variational proximal", obj_types=["theorem"], limit=3)
        assert sem["retrieval_stats"]["embedder_mismatch_count"] == 0
        assert sem["hits"] and sem["hits"][0]["source"]["label"] == "thm:target_monotone"
        assert sem["hits"][0]["score"]["vector"] > 0.95

    # Local OpenAI-compatible HTTP /v1/embeddings server end-to-end (pure stdlib)
    class _EmbedHandler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            vec = _toy_dense_embedder(body.get("input", ""))
            resp = json.dumps({"data": [{"index": 0, "embedding": vec}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), _EmbedHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        endpoint = f"http://127.0.0.1:{port}"
        proc_reidx = subprocess.run(
            [
                sys.executable,
                str(CLI_SCRIPT),
                "--db",
                str(db),
                "--embed-url",
                endpoint,
                "--embed-model",
                "local-bge-m3",
                "reindex-vectors",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_reidx.returncode == 0, proc_reidx.stderr
        reidx_out = json.loads(proc_reidx.stdout)
        assert reidx_out["embedder"] == "http-dense:local-bge-m3"

        proc_srch = subprocess.run(
            [
                sys.executable,
                str(CLI_SCRIPT),
                "--db",
                str(db),
                "--embed-url",
                endpoint,
                "--embed-model",
                "local-bge-m3",
                "search",
                "variational proximal",
                "--types",
                "theorem",
                "--candidate-k",
                "50",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_srch.returncode == 0, proc_srch.stderr
        srch_out = json.loads(proc_srch.stdout)
        assert srch_out["store_role"] == STORE_ROLE
        assert srch_out["hits"][0]["source"]["label"] == "thm:target_monotone"
        assert srch_out["retrieval_stats"]["embedder"] == "http-dense:local-bge-m3"
    finally:
        server.shutdown()
        server.server_close()
