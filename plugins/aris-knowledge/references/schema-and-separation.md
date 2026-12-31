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

- `id`: deterministic ID (`<DOC_ID>-<TYPE_ABBR>-<SEQ>`, e.g. `BOOK01-THM-0004`)
- `type`: `definition | assumption | lemma | theorem | proposition | corollary | proof | remark | example | counterexample | section`
- `source`: `document_id`, `edition`, `year`, `chapter`, `theorem_number`, `label`, `pdf_page`, `pdf_page_end`, `printed_page`, `line_start`, `line_end`, `revision`
- `statement`: `original` (verbatim), `latex`, `normalized`
- `assumptions` & `predicates`: human-readable hypotheses plus normalized machine-checkable predicates
- `conclusion`: extracted conclusion clauses
- `quantifiers`: ordered quantifier signature (e.g. `["forall", "exists"]` vs `["exists", "forall"]`)
- `formula_tokens`: variable-renaming-invariant structural operator tokens
- `dependencies`, `proof_refs`, `counterexample_refs`: explicit graph edges (`depends_on`, `references`, `proves`, `explains`, `boundary_for`)
- `verification`: `{extraction_reviewed, source_checked, applicability_checked, lean_verified}` — all `false` on ingest; `proof_verdict` is always `null`.

## 3. Progressive Disclosure Discipline

1. Run `search` first (returns concise hits + scores + predicates + quantifiers, never dumping entire textbooks into context).
2. Inspect promising hits with `packet <id> --bytes 4096` (bounded 1-hop neighborhood that never silently drops predicates, quantifiers, or counterexamples).
3. Expand full statements or verbatim source pages with `get <id> --include-page` only for the 1–3 theorems you actually plan to rely on.
