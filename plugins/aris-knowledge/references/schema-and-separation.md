# Mathematical research storage and references

## 1. Project storage map

| Authoritative record | Data | How to use it |
|---|---|---|
| `.aris/knowledge/math_kb.sqlite` | External sources, parsed pages, theorem snapshots and literature edges | Save the complete `reference` in the goal or context's `references`. `KnowledgeStore` checks the external store role. Retrieval keeps `proof_verdict=null`. |
| `.aris/runs/math-loop.sqlite3` | Frozen problems, actions, counterexamples, revisions, attempts and budgets | Read with `status`, `event` and `resume`. `export` materializes a review handoff. Each run keeps its own context. |
| `research-wiki/graph/claims.jsonl` and `research-wiki/claims/` | Versioned claim records, human-readable pages and links to immutable audit files | Only `proof-checker` registers an audit decision. Use `check_claim` or a version-pinned `wiki_goal` to revalidate the actual receipts and premises. |

The ARIS-Math JSONL format describes `context`, `goal`, `route`, `evidence` and `memory` records.
`routes.py` reads that format. A snapshot is a view of a run or the Wiki, with no additional database.
`derived_from` records lineage. Each route needs all its premises. An independent route can survive a retraction.
Never use an offline route inspection as a live approval. Keep original literature, proof inputs and review traces.

From the ARIS checkout, inspect a run using its actual context and versioned goal.
For the Wiki use its `WIKI@1` context and its own versioned claim IDs.

```bash
python tools/aris_math.py --root project --run study snapshot --jsonl | python skills/aris-analysis/scripts/routes.py - Analysis@1 Bound@1
python skills/aris-analysis/scripts/routes.py project/research-wiki/graph/claims.jsonl WIKI@1 bound@1
python tools/research_wiki.py check_claim project/research-wiki bound@1
```

See [loop operations](../../../docs/MATH_LOOP.md) and [review receipts and migration](../../../docs/MATH_REUSE.md).
The run ledger and Wiki hold private research. Keep them out of the external index.

### CLI fallback

From the project root, prefer the project helper or a local checkout. For a flat Codex install,
use the recorded checkout. Standalone plugin users can set `ARIS_REPO` directly.

```bash
RAG_CLI=".aris/tools/math_rag/cli.py"
[ -f "$RAG_CLI" ] || RAG_CLI="tools/math_rag/cli.py"
if [ ! -f "$RAG_CLI" ]; then
    if [ -z "${ARIS_REPO:-}" ] && [ -f .aris/installed-skills-codex.txt ]; then
        ARIS_REPO=$(awk -F '\t' '$1=="repo_root"{print $2; exit}' .aris/installed-skills-codex.txt)
    fi
    if [ -z "${ARIS_REPO:-}" ] && [ -f "$HOME/.aris/repo" ]; then
        ARIS_REPO=$(cat "$HOME/.aris/repo")
    fi
    RAG_CLI="${ARIS_REPO:?Set ARIS_REPO to the ARIS checkout}/tools/math_rag/cli.py"
fi
```

Use `--db .aris/knowledge/math_kb.sqlite` with the CLI. The project MCP registration
sets `MATH_RAG_DB` to the absolute path of the same file.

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
