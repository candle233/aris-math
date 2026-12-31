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

### Optional project installation

From the ARIS checkout, choose the host with `--platform claude` or `--platform codex`.
The default 59-skill inventory and the core profile stay unchanged.
Use `--with-knowledge` to add just the three existing plugin workflows alongside the selected ARIS skills.

```bash
bash tools/install_aris.sh "project path" --platform codex --groups theory --with-knowledge
bash tools/install_aris.sh "project path" --platform codex --reconcile --without-knowledge
```

```powershell
.\tools\install_aris.ps1 "project path" -Platform claude -Groups theory -WithKnowledge
.\tools\install_aris.ps1 "project path" -Platform claude -Reconcile -WithoutKnowledge
```

- Preview with `--dry-run` or `-DryRun`. A normal reconcile keeps the previous choice. `--all` and `--profile all` select mainline skills only.
- Registration is project-local in `.mcp.json` for Claude Code and `.codex/config.toml` for Codex. Use a trusted project, restart the host and confirm any project MCP prompt. Codex configuration parsing requires Python 3.11+ or `tomli`. The server runs using the installing Python and the repository's `mcp-servers/math-rag/server.py`. Keep the checkout available.
- A conflicting `math-rag` entry blocks installation. Removal preserves a manually changed registration, other MCP servers and `.aris/knowledge/math_kb.sqlite`. A full uninstall also removes the managed integration.
- The standalone Claude plugin remains available via `claude --plugin-dir ./plugins/aris-knowledge`. Choose one workflow installation method per project.

### Storage boundaries

See the [project storage map](references/schema-and-separation.md) for the external database, research run ledger, Wiki and JSONL route views. Source verification never grants proof approval.
