# Schema and Three-Store Separation

## 1. Three Strictly Separated Stores

Never merge external mathematical literature with the agent's own research attempts or verified theorems:

| Store | Typical Path | Role | Agent Mutation Policy |
|-------|-------------|------|-----------------------|
| **External Literature RAG** (`aris-knowledge`) | `.aris/knowledge/math_kb.sqlite` (`kb_meta.store_role = "external_math_rag"`) | Textbooks, published papers, arXiv LaTeX, lecture notes | Append/re-ingest new source revisions only; **never edit original wording** |
| **Internal Research Memory** | `demo.sqlite` (`memory.py`), `.aris/wiki/` | Agent's proof attempts, failures, counterexamples, retry conditions | Append-only versioned events & conditional evidence |
| **Verified Math Knowledge** | Audited theorems with cross-family review and/or Lean kernel verification | Reusable approved conclusions | Promoted only through independent audit / Lean kernel / human sign-off |

`tools/math_rag/store.py` enforces this boundary in code: opening a SQLite database that lacks `kb_meta.store_role == "external_math_rag"` raises `StoreSeparationError`.

## 2. Canonical Math Object Structure

Every ingested theorem/definition/assumption/lemma/proof/remark/counterexample stores:

- `id` is unique to a revision. Revision 1 retains IDs such as `BOOK01-THM-0004`. Revision 2 uses `BOOK01-THM-0004@r2` even when the position is unchanged.
- `reference` uses `<document_id>@<revision>/<id>#<content_sha256>`. Save it verbatim with downstream citations. All CLI and MCP object lookups accept this value and reject mismatched fields.
- `type`: `definition | assumption | lemma | theorem | proposition | corollary | proof | remark | example | counterexample | section`
- `source`: `document_id`, `edition`, `year`, `chapter`, `theorem_number`, `label`, `pdf_page`, `pdf_page_end`, `printed_page`, `line_start`, `line_end`, `revision`
- `statement`: `original` (verbatim), `latex`, `normalized`
- `assumptions` and `predicates` contain the candidate hypotheses and signed premise names. A negated premise may have the name `not_convex`.
- `conditions` retains the original wording, role, polarity, subject, scope, limit, ambiguity flag and half-open character offsets `[start, end)` within `statement.original`. Unknown fields are null. Conclusions and ambiguous clauses cannot satisfy a premise.
- `conclusion`: extracted conclusion clauses
- `quantifiers`: ordered quantifier signature (e.g. `["forall", "exists"]` vs `["exists", "forall"]`)
- `formula_tokens`: variable-renaming-invariant structural operator tokens
- `dependencies`, `proof_refs`, `counterexample_refs`: explicit graph edges (`depends_on`, `references`, `proves`, `explains`, `boundary_for`)
- `verification.source_checked_historically` records whether a source check was marked for this revision. `source_current` requires an intact snapshot, the current revision, full coverage and a matching disk file. `source_checked` requires both. The flags for extraction review, applicability and Lean verification remain separate. `proof_verdict` stays null.

## Versioned snapshots

- An update archives the previous source metadata and parsed pages in the same transaction that writes the new index. Older statements, graph edges and verification history stay accessible by ID or reference. `get --include-page` includes the stored text, including the LaTeX source for TeX records. Keep original PDFs separately. Stored PDF pages are text extractions.
- The cache compares the source digest, parser and backend versions, requested adapter, page cap, actual page manifest and source metadata. Changing a cap or parser creates a fresh revision even for the same bytes. Changing source bytes under the same document ID requires `--update`.
- A v1 database opens read-only without changes. Its first writable open installs the history tables. Re-ingest the sources to regenerate object and proof metadata. Existing v1 records remain available for inspection, and a previous digest-only check cannot count as a current check. Versions already overwritten by an older installation cannot be restored from that database.
- `VERIFIED_EXACT` covers the complete extracted text, its stored locator and disk digest. Check `number_check` and visually confirm printed numbering, OCR and completeness. Native LaTeX counters may differ from the numbers in a compiled document.

## 3. Progressive Disclosure Discipline

1. Run `search` first (returns concise hits + scores + predicates + quantifiers, never dumping entire textbooks into context).
2. Inspect promising hits with `packet <id> --bytes 4096` (bounded 1-hop neighborhood that never silently drops predicates, quantifiers, or counterexamples).
3. Expand full statements or verbatim source pages with `get <id> --include-page` only for the 1–3 theorems you actually plan to rely on.
