# `aris-knowledge` Plugin — Shared External Mathematical Knowledge Base

Lightweight, domain-agnostic knowledge plugin shared across all ARIS-Math research domains (mathematical finance, optimization theory, analysis, and Lean 4 formalization).

## Design: 3 Skills + Underlying Engine + On-Demand References

Instead of creating dozens of micro-skills for parsing, chunking, embedding, indexing, and graph traversal, all deterministic operations live in [`tools/math_rag/`](../../tools/math_rag/) (CLI) and [`mcp-servers/math-rag/`](../../mcp-servers/math-rag/) (MCP server), while this plugin maintains only **3 workflow skills**:

| Skill | Responsibility |
|-------|---------------|
| `knowledge-ingest` | Import LaTeX sources, full-length PDF textbooks/papers, MinerU/Docling exports, and Markdown notes; verify full page coverage and strict store separation |
| `knowledge-search` | Hybrid retrieval (BM25 + trigram + bilingual Chinese↔English semantic + formula structure + dependency graph + Mathlib cross-check) using progressive-disclosure packets |
| `knowledge-verify` | Verify verbatim source/page/theorem number, check assumption & quantifier compatibility against the active model, and compare theorem strength |

On-demand specifications live under [`references/`](references/) and are loaded only when relevant (Progressive Disclosure).

## Usage

### Direct CLI (zero external dependencies beyond Python 3.10+)

```bash
python3 tools/math_rag/cli.py --db .aris/knowledge/math_kb.sqlite ingest textbook.tex --domains probability,mathematical_finance
python3 tools/math_rag/cli.py --db .aris/knowledge/math_kb.sqlite search "可选停时定理 鞅"
python3 tools/math_rag/cli.py --db .aris/knowledge/math_kb.sqlite packet <OBJECT_ID> --bytes 4096
python3 tools/math_rag/cli.py --db .aris/knowledge/math_kb.sqlite check-assumptions <OBJECT_ID> --model '{"martingale":"satisfied","bounded_stopping_time":"unsatisfied","time_domain":"continuous_time"}'
python3 tools/math_rag/cli.py --db .aris/knowledge/math_kb.sqlite verify-source <OBJECT_ID>
```

Save the complete `reference` from each result. It works wherever a CLI or MCP tool accepts `object_id`. A reference pins the document, revision, object and content digest. Search covers the latest revision. A later import preserves earlier pages and proof links for direct lookup.

Read [revision and verification semantics](references/schema-and-separation.md) before relying on a historical check. The [assumption checklist](references/assumption-checklist.md) shows how to supply a sequence, limit and domain for one-way implications.

### Claude Code Plugin + Optional MCP Server

```bash
claude --plugin-dir ./plugins/aris-knowledge
claude mcp add math-rag -s user -- python3 "$HOME/aris_repo/mcp-servers/math-rag/server.py"
```

### Strict Architectural Boundary

- **External Literature RAG** (`.aris/knowledge/math_kb.sqlite`, `store_role = "external_math_rag"`): read-only external textbooks, papers, and lecture notes. Agents never edit original statements in place.
- **Internal Research Memory** (`memory.py`, `.aris/wiki/`): agent's own proof attempts, failures, counterexamples, and open obligations. Stored in a separate database; `KnowledgeStore` refuses to open a research-memory SQLite file.
- **Verified Proof Status**: external RAG retrieval never certifies a proof (`proof_verdict` is always `null`).
