# Source Priority and Parser Adapters

## 1. Source Ingestion Priority

1. **LaTeX source (`.tex`, `.ltx`) — Preferred whenever available**:
   - Exact theorem/definition/assumption/proof environments, custom `\newtheorem` declarations, `\label`/`\ref`/`\eqref`/`\cref` dependency edges, exact formula syntax, and source line ranges.
   - Always retain the corresponding PDF path/citation metadata for published-page cross-checking when both exist.
2. **Pre-parsed high-fidelity formula exports (MinerU / Docling)**:
   - MinerU `*_content_list.json` (`page_idx`, `type=equation|text`) or Markdown with `<!-- page: N -->` markers.
   - Docling JSON (`texts` + `prov[].page_no` + `label=formula`) or Markdown.
   - Preferred for scanned or formula-heavy textbooks where plain PDF text extraction loses subscripts/integrals.
3. **Direct local PDF (`.pdf`) — Full-document coverage**:
   - `tools/math_rag/parsers.py` defaults to `max_pages=None` (reads **every page** of the PDF via `pymupdf` → `pypdf` → `pdfplumber`, or optional `--parser mineru` / `--parser docling`).
   - Explicitly records `page_count`, `pages_parsed`, and `truncated` (`false` unless the user intentionally passed `--max-pages`).
   - Unlike upstream `/research-lit` (`MAX_LOCAL_PAPERS=20`, first 3 pages) or Zotero MCP's default 50-page limit, `aris-knowledge` never silently truncates textbooks or skips appendix proofs.
4. **Markdown lecture notes / Obsidian notes (`.md`)**:
   - Parses YAML frontmatter, headings, Obsidian theorem callouts (`> [!theorem]`, `> [!proof]`), and `**Theorem X.Y**` blocks.

## 2. Zotero MCP & External Textbook Caveat

When using Zotero MCP alongside `aris-knowledge`:
- Zotero MCP's upstream defaults cap PDF extraction (e.g., 50 pages per file, paragraph chunking off by default).
- For full textbooks and long appendix proofs, ingest the local PDF or LaTeX source directly into `aris-knowledge` and confirm `truncated: false` and `pages_parsed == page_count` in the ingest JSON report.

## 3. Verifying Ingestion Quality

After ingesting a textbook or key paper:
1. Check `truncated == false` and `pages_parsed == page_count`.
2. Inspect `object_type_counts` (`theorem`, `lemma`, `definition`, `assumption`, `proof`, `counterexample`).
3. Run `audit` to catch orphan proofs or stale source files.
4. Spot-check formulas of critical theorems against the original PDF page (`verify-source <id>` + `get <id> --include-page`), especially when parsed from plain PDF rather than LaTeX/MinerU/Docling.
