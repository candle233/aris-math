---
name: knowledge-ingest
description: "Ingest and update external mathematical literature (LaTeX sources, full-length PDF textbooks and papers, MinerU/Docling exports, lecture notes) into the shared ARIS-Math external knowledge base with theorem-level object segmentation and dependency indexing. Use when the user asks to import textbooks, papers, LaTeX sources, or lecture notes into the math RAG store, update a document revision, or audit ingestion coverage."
argument-hint: "<file-or-dir> [— db: .aris/knowledge/math_kb.sqlite, domains: ..., parser: auto, update: false]"
allowed-tools: Bash(*), Read, Glob, mcp__math-rag__*
---

# Knowledge Ingest — External Mathematical Literature Import

Target source(s): **$ARGUMENTS**

## When to Use

Invoke `/knowledge-ingest` when adding, updating, or auditing **external** mathematical sources in the shared RAG store:
- LaTeX sources (`.tex`, `.ltx`) — **preferred whenever available** for exact theorem environments, formulas, and `\ref` dependency edges.
- PDF textbooks, monographs, and papers (`.pdf`) — indexed across **all pages** by default (no 3-page or 50-page truncation).
- Pre-parsed formula-preserving exports: MinerU `*_content_list.json` / Markdown, Docling JSON / Markdown.
- Markdown lecture notes / Obsidian notes (`.md`).

**Do NOT use** this skill to store the agent's own unverified guesses, proof attempts, or session failure logs — those belong in internal research memory (`memory.py` / `.aris/wiki/`), never in the external literature RAG store.

## Progressive Disclosure References

Load only what is needed for the current task:
- Source priority, MinerU/Docling/Zotero full-page caveats → [`../../references/parser-adapters.md`](../../references/parser-adapters.md)
- Schema & three-store separation contract → [`../../references/schema-and-separation.md`](../../references/schema-and-separation.md)

## Backend Resolution (MCP-first, CLI fallback)

1. If `mcp__math-rag__*` tools are available, call `kb_ingest`, `kb_stats`, and `kb_audit`.
2. Otherwise resolve `$RAG_CLI` cleanly:
   ```bash
   RAG_CLI="tools/math_rag/cli.py"
   [ -f "$RAG_CLI" ] || { [ -f "$HOME/.aris/repo" ] && RAG_CLI="$(cat "$HOME/.aris/repo")/tools/math_rag/cli.py"; }
   ```
   Default external KB path: `.aris/knowledge/math_kb.sqlite` (override via `— db: <path>` or `MATH_RAG_DB`).

## Workflow

### Step 1: Verify Store Separation & Source Priority

1. Confirm target `--db` points to an **external RAG database** (`.aris/knowledge/...`), NEVER to `demo.sqlite` or an internal research memory DB. (`KnowledgeStore` enforces `kb_meta.store_role == "external_math_rag"` and fails closed on mismatch.)
2. If both `.tex` source and `.pdf` exist for the same paper/book, ingest the `.tex` source first (and record the PDF citation/edition metadata) so formulas and `\ref` edges are exact.
3. For formula-heavy scanned PDFs, prefer `--parser mineru` / `--parser docling` or ingest pre-exported MinerU/Docling JSON if available; otherwise use `--parser auto` (full-page PyMuPDF/pypdf/pdfplumber).

### Step 2: Ingest Full Document(s)

- Single file:
  ```bash
  python3 "$RAG_CLI" --db .aris/knowledge/math_kb.sqlite ingest "<path>" \
    --domains "<comma-separated-domains>" \
    --parser auto
  ```
- Updating a revised paper or new book edition: pass `--update` (increments `revision` and resets `verification.source_checked` to `false` so stale checks are never carried over).
- A changed parser, page cap or coverage can produce a revision with identical source bytes. Confirm the stored `revision`, `extraction` settings and coverage in the response. Old references keep their snapshots.
- Never pass `--max-pages` on formal textbooks or papers unless explicitly running a quick diagnostic; verify `truncated: false` and `pages_parsed == page_count`.

### Step 3: Post-Ingest Coverage & Health Check

Run `stats` and `audit`:
```bash
python3 "$RAG_CLI" --db .aris/knowledge/math_kb.sqlite stats
python3 "$RAG_CLI" --db .aris/knowledge/math_kb.sqlite audit
```

Report concisely:
- `doc_id`, `revision`, `source_type`, `parser_used`, `pages_parsed / page_count`, `truncated`
- Extracted math object counts by type (`definition`, `assumption`, `lemma`, `theorem`, `proposition`, `corollary`, `proof`, `remark`, `counterexample`) and `edges_count`
- Any audit warnings (`TRUNCATED_DOCUMENT`, `ORPHAN_PROOF`, `SOURCE_FILE_MODIFIED`)

## Completion Criteria & Guardrails

- All requested files ingested with `truncated: false` (or explicit warning if a parser or user cap truncated pages).
- Zero writes to internal research memory (`memory.py` / `.aris/wiki/`).
- Every newly ingested object starts with `verification.source_checked = false`, `applicability_checked = false`, `lean_verified = false`, and `proof_verdict = null`.
