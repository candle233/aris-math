# Math RAG MCP Server (`math-rag`)

Zero-dependency local MCP server exposing the shared ARIS-Math external mathematical knowledge base (`tools/math_rag/`).

## Design Principles

1. **Theorem-level indexing** — segments LaTeX sources, full-length PDF textbooks/papers (no 3-page or 50-page silent truncation), MinerU `*_content_list.json`, Docling JSON, and Markdown notes into `definition`, `assumption`, `lemma`, `theorem`, `proposition`, `corollary`, `proof`, `remark`, `example`, and `counterexample` objects with dependency edges.
2. **Strict store separation** — enforces `kb_meta.store_role = "external_math_rag"` and refuses to open internal research-memory databases such as `.aris/runs/math-loop.sqlite3`.
3. **Hybrid retrieval + assumption gating** — combines BM25 (SQLite FTS5), CJK/Unicode trigram, bilingual Chinese↔English concept vectors, formula-structure tokens, dependency graphs, and explicit assumption/quantifier compatibility checks (`kb_check_assumptions`).
4. **Never fabricates proofs** — every retrieved or verified object returns `"proof_verdict": null`.

## Project registration

Use [the optional installer](../../plugins/aris-knowledge/README.md#optional-project-installation)
for Claude Code or Codex. The host starts the local server on demand.

Optional environment variable:
- `MATH_RAG_DB` — default SQLite KB path (defaults to `.aris/knowledge/math_kb.sqlite`).

## Exposed MCP Tools

| Tool | Purpose |
|------|---------|
| `kb_ingest` | Ingest `.tex`, `.pdf`, `.md`, MinerU JSON, or Docling JSON (full page coverage by default) |
| `kb_search` | Hybrid search (BM25 + trigram + bilingual semantic + formula + type/domain/assumption filters) |
| `kb_get` | Fetch full structured theorem record (and optional verbatim source pages) |
| `kb_packet` | Progressive-disclosure byte-budgeted JSON packet with 1-hop neighbor IDs |
| `kb_graph` | Traverse upstream definitions/assumptions/lemmas, proofs, remarks, and counterexamples |
| `kb_check_assumptions` | Compare theorem assumptions & quantifier order against current model conditions |
| `kb_verify_source` | Verify excerpt against stored verbatim snapshot and on-disk file SHA-256 |
| `kb_stats` | Document, page, object-type, and truncation summary |
| `kb_audit` | Check for truncated documents, modified disk files, orphan proofs, unverified extractions |
