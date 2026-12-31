---
name: knowledge-search
description: "Search the shared ARIS-Math external mathematical knowledge base using hybrid retrieval (BM25 + trigram + bilingual Chinese/English semantic vectors + formula structure + type/domain/assumption filters + dependency graph) and progressive-disclosure packets. Use when looking up theorems, definitions, proofs, counterexamples, or related literature across ingested textbooks, papers, and notes."
argument-hint: "<query> [— types: ..., domains: ..., require: ..., exclude: ..., formula: ..., limit: 10]"
allowed-tools: Bash(*), Read, mcp__math-rag__*
---

# Knowledge Search — Theorem-Level Hybrid Math RAG

Query: **$ARGUMENTS**

## When to Use

Invoke `/knowledge-search` whenever a mathematical research task needs external theorems, definitions, assumptions, proofs, or counterexamples from ingested textbooks, papers, monographs, or lecture notes — including **cross-language queries** (e.g., Chinese research question retrieving English theorems/LaTeX).

For formal Mathlib lemmas in Lean 4 projects, pair this with `/lean4` (`lean4-skills-search-mathlib` / `lean_loogle` / `lean_leansearch`) so informal literature and formal Mathlib statements are cross-checked separately.

## Progressive Disclosure References

Load on demand only:
- Schema, packet budget & three-store separation → [`../../references/schema-and-separation.md`](../../references/schema-and-separation.md)

## Backend Resolution (MCP-first, CLI fallback)

1. If `mcp__math-rag__*` tools are available, call `kb_search`, `kb_packet`, `kb_graph`, and `kb_get`.
2. Without MCP, [resolve `$RAG_CLI` from the installed checkout](../../references/schema-and-separation.md#cli-fallback).
   Resolve relative references from the physical skill directory after following its symlink or junction.

## Workflow (Progressive Disclosure — Do Not Flood Context)

### Step 1: Hybrid Candidate Recall

Run filtered hybrid search (combine text query with optional `--formula`, `--types`, `--domains`, `--require`, `--exclude`):

```bash
python3 "$RAG_CLI" --db .aris/knowledge/math_kb.sqlite search "<query>" \
  --types theorem,lemma,definition,assumption,counterexample \
  --limit 10
```

- When searching by equation/inequality structure (e.g., `\mathbb{E}[M_\tau] = \mathbb{E}[M_0]` or `\|I D_h - D\|`), pass `--formula "<latex>"` so variable-renaming-invariant structural tokens are boosted.
- Use `--require` / `--exclude` predicates (e.g. `--require continuous_time --exclude discrete_time`) to filter mismatched mathematical settings early.

### Step 2: Inspect 1-Hop Context via Byte-Budgeted Packet

Before expanding full textbook pages or long proofs, fetch compact packets for the top 1–3 candidate IDs:

```bash
python3 "$RAG_CLI" --db .aris/knowledge/math_kb.sqlite packet <OBJECT_ID> --bytes 4096
```

Check immediately:
- `predicates` and `quantifiers` (spot discrete-vs-continuous or pointwise-vs-uniform mismatches immediately)
- `counterexample_refs` (surface known boundary failures before citing a theorem!)
- `one_hop_neighbors` and `complete_one_hop` (if `false`, fetch specific neighbor IDs with `graph` or `get`)

### Step 3: Traverse Dependency Graph & Expand Selectively

Only for the 1–3 candidates that fit the research problem:
- Fetch upstream `Definition` / `Assumption` / `Lemma` nodes and linked `Proof` / `Counterexample` nodes:
  ```bash
  python3 "$RAG_CLI" --db .aris/knowledge/math_kb.sqlite graph <OBJECT_ID> --depth 2 --direction both
  ```
- Fetch verbatim statement (and original page text when needed for verification):
  ```bash
  python3 "$RAG_CLI" --db .aris/knowledge/math_kb.sqlite get <OBJECT_ID> --include-page
  ```

### Step 4: Hand Off to Verification

Never apply a retrieved theorem directly from search scores. Save the full `reference` from each selected hit, including its revision and content digest. Pass that reference as the object ID to `/knowledge-verify` to check source integrity, assumptions, and quantifier alignment against the active model.

## Output & Guardrails

- Present a concise candidate table: `ID | Type | Title & Source (doc, number, page/lines) | Predicates & Quantifiers | Score | Counterexamples`.
- Explicitly preserve `proof_verdict: null` and `verification` flags — high BM25/vector similarity is a retrieval lead, **never** proof of applicability or mathematical correctness.
- Keep external literature leads clearly distinct from internal research memory (`.aris/runs/math-loop.sqlite3` and `research-wiki/`).
