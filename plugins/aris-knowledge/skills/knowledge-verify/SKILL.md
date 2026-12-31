---
name: knowledge-verify
description: "Verify external mathematical RAG hits against original source text, pages, theorem numbers, and active research-model assumptions/quantifiers before citing or applying a theorem in a proof. Use when checking whether a retrieved theorem legally applies to the current model, auditing citations/editions/pages, or comparing theorem strength."
argument-hint: "<object-id> [— model: <json-or-@file>, target-statement: ..., mark-checked: false]"
allowed-tools: Bash(*), Read, mcp__math-rag__*
---

# Knowledge Verify — Source Fidelity & Assumption Applicability Audit

Target object(s) & active model: **$ARGUMENTS**

## When to Use

Invoke `/knowledge-verify` **before** relying on any externally retrieved theorem, lemma, or definition in a proof, derivation, or paper citation:
- Checking whether all hypotheses, time/space domains, and quantifier orders legally match the current model (e.g., continuous-time unbounded stopping time vs discrete-time bounded Optional Stopping Theorem).
- Confirming exact wording, edition, chapter, theorem number, PDF/printed page, and disk file freshness against the original source.
- Comparing two theorem versions (strengthening vs weakening of hypotheses and conclusions).

## Progressive Disclosure References

Load [`../../references/assumption-checklist.md`](../../references/assumption-checklist.md) when evaluating subtle probabilistic, analytic, optimization, or financial assumptions.

## Backend Resolution (MCP-first, CLI fallback)

1. If `mcp__math-rag__*` tools are available, call `kb_verify_source`, `kb_check_assumptions`, `kb_graph`, and `kb_get`.
2. Without MCP, [resolve `$RAG_CLI` from the installed checkout](../../references/schema-and-separation.md#cli-fallback).
   Resolve relative references from the physical skill directory after following its symlink or junction.

## Workflow

### Step 1: Verify Source Fidelity

```bash
python3 "$RAG_CLI" --db .aris/knowledge/math_kb.sqlite verify-source <OBJECT_ID>
```

Check:
- `status == "VERIFIED_EXACT"` (if `SOURCE_MODIFIED_STALE`, re-ingest with `/knowledge-ingest --update`; if `EXCERPT_MISMATCH`, inspect raw page via `get <OBJECT_ID> --include-page` and flag extraction error).
- `truncated_document == false`.
- Inspect upstream `Definition` and `Assumption` nodes via `graph <OBJECT_ID> --direction out` so standing chapter assumptions (e.g., "Throughout Chapter 3, $X$ is reflexive and $f$ is l.s.c.") are not missed!

Use the saved `reference` for all lookups. Compare `source.revision` to `source.current_revision` and check `verification.source_current`. A past check in `source_checked_historically` alone cannot support current use. For `SUPERSEDED_REVISION`, `SNAPSHOT_OK_TRUNCATED` or `LEGACY_REINGEST_REQUIRED`, retrieve the current full extraction and review it again.

Only pass `--mark-checked` after confirming the complete statement, numbering and formulas against the original. Generated TeX counters and OCR need independent inspection even when the snapshot matches.

### Step 2: Check Assumption & Quantifier Compatibility

Encode the active research model honestly (distinguish `"satisfied"`, `"unsatisfied"`, and `"unproved"` — never mark an unproved condition as satisfied) and run:

```bash
python3 "$RAG_CLI" --db .aris/knowledge/math_kb.sqlite check-assumptions <OBJECT_ID> \
  --model '{"martingale":"satisfied","stopping_time":"satisfied","bounded_stopping_time":"unsatisfied","uniformly_integrable":"unproved","time_domain":"continuous_time"}'
```

Review `conditions` for subject, scope, polarity and role. To use one-way implications, supply bound facts as shown in the [checklist](../../references/assumption-checklist.md). Never promote a conclusion or a proof-body citation into a premise or proof target.

If the target claim has quantifiers (e.g., uniform convergence vs pointwise convergence), also pass `--target-quantifiers exists,forall` or `--target-statement "..."`.

### Step 3: Interpret Verdict & Compare Alternatives

| Verdict | Required Action |
|---------|----------------|
| `INAPPLICABLE` | **Block direct use.** Report exact `conflicts` and `quantifier_mismatch`. Run `recommended_queries` via `/knowledge-search` (or Mathlib via `/lean4`) to locate a compatible theorem version or construct a bridging lemma / counterexample. |
| `CONDITIONAL_MISSING_OBLIGATIONS` | List every item in `missing_obligations` as an explicit open proof obligation. Do not treat the target step as proved until each obligation is discharged. |
| `CANDIDATE_APPLICABLE_NEEDS_SOURCE_CHECK` | All extracted machine-checkable predicates matched, **but** manually inspect verbatim prose for side conditions not captured by predicates (standing chapter hypotheses, measurability, edge cases, constants). |
| `MANUAL_CHECK_REQUIRED` | Resolve `manual_checks`, unknown predicates, unaligned objects or scopes, and source issues. Inspect the original text and upstream `Assumption` nodes. |

### Step 4: Theorem Comparison (When Multiple Candidates Exist)

When comparing Theorem A vs Theorem B, present a side-by-side table:
- Hypotheses (strictly weaker / stronger / incomparable)
- Domain & quantifiers (finite vs infinite dim, discrete vs continuous, pointwise vs uniform)
- Conclusion strength & explicit constants
- Known counterexamples (`counterexample_refs`)
- Formalization status (separate Lean 4 check — never conflate informal RAG check with `lean_verified`)

## Hard Guardrails

- **Never fabricate applicability**: an unproved condition (e.g., uniform integrability, Novikov condition, Slater CQ, uniform stability) MUST stay in `missing_obligations`.
- **Never upgrade RAG verification to a proof**: `proof_verdict` stays `null`; formal proof acceptance belongs to `/proof-checker`, `/lean-formalize`, `/lean4`, and human sign-off.
- **Record failures honestly**: if an external theorem turns out to be `INAPPLICABLE` due to a domain/assumption gap, log the failure boundary and alternative route in internal research memory — never mutate the external RAG excerpt.
