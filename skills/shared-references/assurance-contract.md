# Assurance Contract

ARIS audits emit machine-readable verdicts. The `assurance` axis decides whether
those verdicts are advisory (draft mode) or load-bearing gates (submission mode).
This contract is referenced by `paper-writing`, `paper-claim-audit`, `citation-audit`,
`proof-checker`, and the external verifier (canonical name `verify_paper_audits.sh`;
callers resolve the actual path via `integration-contract.md` §2).

Reviewer selection and actual-model evidence follow
[reviewer-backends.md](reviewer-backends.md) and
[reviewer-routing.md](reviewer-routing.md). Claude Code retains Codex MCP as its
host default; a project or invocation may select another supported route. The
transport does not change an audit's evidence or acceptance requirements.

## Why a separate axis from `effort`

Historically `effort` (lite/balanced/max/beast) was conflated with audit strictness.
The result: `effort: beast` did not guarantee mandatory audits ran — phases were
gated by content detectors (e.g. `if \begin{theorem} exists`) and could silently
skip. A user reported `effort: beast` produced a "draft-quality" paper with all
three submission-gate audits skipped.

The fix is to split the concerns:

| Axis | Controls | Default |
|------|----------|---------|
| `effort` | depth/cost (papers, rounds, ideation) | `balanced` |
| `assurance` | audit strictness — silent-skip-allowed vs verdict-required | derived from `effort` (see mapping) |

Override either independently: `— effort: balanced, assurance: submission` is
legal and means "normal depth, but every audit must emit a verdict before
finalization."

## Assurance Levels

### `draft` — current behavior, no breakage
- Audits run only if their content detector matches.
- Silent skip allowed.
- `paper-writing` Phase 6 produces a final report regardless.
- For: rapid iteration, exploratory drafts, early-stage research.

### `submission` — load-bearing audits
- All mandatory audits **must** emit a verdict (one of the 6 below).
- Silent skip is **forbidden**.
- `paper-writing` Phase 6 invokes `verify_paper_audits.sh` (resolved per
  `integration-contract.md` §2); non-zero exit blocks Final Report.
- The Final Report tags itself `submission-ready: yes/no` based on verifier output.
- For: conference / journal submission, anything you'd put your name on.

## Default Mapping (derived if `assurance` not given)

| `effort` | implied `assurance` |
|----------|---------------------|
| `lite` | `draft` |
| `balanced` | `draft` |
| `max` | `submission` |
| `beast` | `submission` |

This means a user passing only `— effort: beast` automatically gets full audit
enforcement — matching their intent ("turn everything up"). Users wanting
strict audits at lower depth pass `— assurance: submission` explicitly.

## Verdict State Machine

Every mandatory audit must emit exactly one of these — never silent skip:

| Verdict | Meaning | Audit ran? | Submission-blocking? |
|---------|---------|-----------|----------------------|
| `PASS` | All checks passed | Yes | No |
| `WARN` | Issues found, none disqualifying | Yes | No |
| `FAIL` | Disqualifying issues found | Yes | **Yes** |
| `NOT_APPLICABLE` | Detector negative; nothing to audit (e.g., no theorems in paper, no `\cite`s, no numeric claims) | Audit phase ran, child audit invocation may have been skipped | No |
| `BLOCKED` | Audit should apply but prerequisites are missing or unsupported (e.g., paper has numeric claims but no `results/` directory; paper cites references but `.bib` missing) | Could not complete | **Yes** |
| `ERROR` | Audit invocation failed (network, timeout, malformed reviewer output) | Attempted but errored | **Yes** at submission |

### Why `NOT_APPLICABLE` is not the same as `SKIP`

`NOT_APPLICABLE` means **the audit phase ran**, the detector returned negative,
and a verdict artifact was written documenting "we checked, there's nothing to
verify." This is verifiable from outside the LLM — the artifact file exists.

A silent skip leaves no record. There's no way to distinguish "we checked and
there was nothing" from "we forgot." This contract makes that distinction
mandatory.

### Why `BLOCKED` is more dangerous than `NOT_APPLICABLE`

`BLOCKED` means the audit *should* have run but cannot. Example: a paper claims
`accuracy = 89.2%` but has no `results/` directory to verify against. That's not
"nothing to audit" — that's "we cannot verify a load-bearing claim." Treating
this as `SKIP` masks the danger; `BLOCKED` surfaces it and blocks submission.

## Required Audit Artifact Schema

Every mandatory audit must write a JSON artifact (and may also write a
human-readable Markdown sibling). The JSON must contain at minimum:

```json
{
  "audit_skill": "paper-claim-audit",       // citation-audit, proof-checker, etc.
  "verdict": "PASS",                         // one of the 6 above
  "reason_code": "all_numbers_match",        // skill-specific short string
  "summary": "Verified 23 numeric claims against 4 result files; no mismatches.",
  "audit_scope": {
    "required_inputs": ["main.tex", "sections/5.evidence.tex", "/Users/me/project/results/run_2026_04_19.json"],
    "exceptions": {}
  },
  "audited_input_hashes": {
    "main.tex":                          "sha256:a3f8...",
    "sections/5.evidence.tex":           "sha256:b2d1...",
    "/Users/me/project/results/run_2026_04_19.json": "sha256:c9e4..."
  },
  "trace_path": ".aris/traces/paper-claim-audit/2026-04-21_run01/",
  "thread_id":  "019dae73-fc12-4ab8-...",
  "executor_model": "claude-opus-4-8",
  "executor_family": "anthropic",
  "reviewer_model": "gpt-6-astra",
  "reviewer_family": "openai",
  "review_independence": "cross-family",
  "acceptance_status": "accepted",
  "reviewer_reasoning": "xhigh",
  "generated_at": "2026-04-21T14:23:01Z",
  "details": {
    // skill-specific structured data
  }
}
```

Field semantics:

- **`audited_input_hashes`** — SHA256 of every file the audit consumed.
  - Keys are **paths relative to the paper directory** (the argument
    passed to `verify_paper_audits.sh`) for files inside it, or
    **absolute paths** for files outside it (e.g. `../results/run.json`
    is legal but `/Users/me/project/results/run.json` is more portable).
    Do NOT prefix in-paper files with `paper/` — the verifier already
    resolves relative to the paper dir and `paper/paper/main.tex` will
    false-fail. The verifier rehashes the current files and flags `STALE`
    if any hash changed since the audit ran. (User edited `main.tex`
    after running `paper-claim-audit`? The next verifier run will catch it.)
- **`trace_path`** — directory containing the full reviewer prompt + response
  pair, per `review-tracing.md`. Required for mandatory audits — not optional.
- **`thread_id` or `agent_id`** — durable reviewer handle. MCP routes use a
  thread ID; Codex `spawn_agent` routes use an agent ID. At least one is required.
- **`reviewer_model`** — actual backend-reported model, with its evidence source
  preserved in the trace. A requested alias or bridge name is not actual model
  evidence. Derive both model families from their identities: Claude Code can
  run DeepSeek and Antigravity can run Claude. The family relation is distinct
  from independent identity attestation.
- **`reviewer_reasoning`** — actual reported effort, or `null` when unavailable
  (for example, the local Claude Code bridge does not expose effort). The key
  remains required. Missing effort evidence does not relax model-identity checks.
- **`review_independence`** — `same-family`, `cross-family`, or `deterministic`.
  `deterministic` is valid ONLY for what a process can actually decide
  (compilation, schema validity, hash freshness, test suites) — the audit
  aggregator REJECTS a deterministic label on the four semantic paper audits
  (proof / claims / citations / attack), which only a cross-family model
  review can accept.
  **`acceptance_status`** remains `provisional` for same-family review. A positive
  model review can be `accepted` only after successful completion within the
  required scope, with known different actual executor/reviewer families. A
  same-family positive review may stop the drive loop provisionally. Provider
  selection, effort settings or installation of an overlay do not confer
  acceptance. Failed, unknown-identity or incomplete reviews never become a
  fabricated PASS. A deterministic verifier can accept only what it actually
  checks, subject to the semantic-audit restriction above. Neither metadata
  field rewrites the substantive verdict.
- **`generated_at`** — UTC ISO-8601 timestamp.

For cross-family `PASS`/`WARN` artifacts, `acceptance_status` must be
`accepted`; same-family artifacts always require `provisional`. Cross-family
`FAIL`, `ERROR` and `BLOCKED` artifacts may record `provisional` for new routes,
or retain the historical `accepted` classification of review evidence. Both
forms are schema-readable and still block submission by their substantive
verdict. Unknown model identity remains blocking regardless of that label.

## Manuscript scope and partial audits

Before each submission audit, resolve `$AUDIT_VERIFIER` per
`integration-contract.md` §2 and run `bash "$AUDIT_VERIFIER" paper/ --manifest-only`.
This writes `paper/.aris/audit-input-manifest.json` with `required_inputs`,
`input_hashes`, `recorders` and discovery `issues`. A nonzero exit means the
inventory needs attention. Preserve partial findings and emit `BLOCKED` if a
required input is unavailable.

- Use the paper directory as the submission bundle. Compile with TeX's
  `-recorder` option when available. The verifier reads project inputs in
  `.fls` files, including generated files and external paths, and ignores
  TeX installation files and auxiliary build state. Rebuild when a recorder
  predates its inputs. The verifier never executes TeX.
- Static discovery always supplements the recorder. It follows literal TeX
  imports, bibliography and asset references. It includes local TeX, data,
  formal proof sources and files under attachment directories such as
  `appendix/`, `proofs/`, `tables/`, `generated/` and `supplementary/`.
  Keep unrelated drafts outside the bundle. Static scans cannot expand arbitrary
  macros. Use a fresh recorder for dynamic includes and inspect the inventory.
- Register unusual or external dependencies in `paper/.aris/audit-inputs.json`,
  e.g. `{"inputs":["../formal/Theorem.lean","../data/estimate.json"]}`.
  This file and its entries add requirements. They cannot exclude files.
- Each audit's `audit_scope.required_inputs` lists the entire baseline and any
  additional evidence required for that audit. Screen the full baseline even
  for `NOT_APPLICABLE`. Hash only material actually examined, using its bytes
  at review time. Do not fill missing hashes from a later inventory.
- `audit_scope.exceptions` maps each omitted path to a nonblank reason. Use
  `{}` for complete review. A reason records a gap and leaves submission
  blocked. Preserve covered inputs and rerun the affected audit.
- Every verdict needs a nonempty `audited_input_hashes` object and a real
  `trace_path` with saved review content. A request and metadata alone
  leave the review unverified. Legacy artifacts without
  `audit_scope` can be provisional only if independently complete and fresh.

## Verifier Contract

Run `bash "$AUDIT_VERIFIER" paper/ --assurance submission` for the final gate.
The verifier rediscovers dependencies from current files, ignoring cached
inventories. It checks each of the four artifacts separately against the new
inventory and that audit's own additional requirements, validates metadata
and verdicts, and rehashes all declared digests. The JSON report contains
`input_manifest` and per-audit `coverage` with `status` (`complete`, `partial`,
`none`), covered, missing and stale paths, and exception reasons.

At submission, discovery errors, incomplete coverage, schema errors, missing
evidence, stale files and `FAIL`, `BLOCKED` or `ERROR` yield exit 1 and
`overall_assurance=blocked`. Draft issues are advisory and prevent acceptance.
Exit 0 may still be `provisional` for same-family or legacy evidence.
Only complete, fresh cross-family reviews can give `accepted` for the
four semantic audits. The verifier checks the evidence records and file
freshness. It cannot establish that the reviewer understood a proof.

## Subskill Contract: "Always Emit, Never Block"

Child audit skills (`paper-claim-audit`, `citation-audit`, `proof-checker`, `kill-argument`)
follow this contract:

- **Always emit a verdict artifact**, even on detector-negative or error paths.
- **Never block** the parent's flow themselves — they only emit verdicts.
- **The parent skill** (`paper-writing` Phase 6 + verifier) decides whether a
  given verdict blocks finalization. This decision lives in *one* place
  (`assurance` axis + verifier), not duplicated across child skills.

Earlier wording in `paper-claim-audit` and `citation-audit` (e.g., "audit is
advisory, never blocking") referred to this division of labor — but conflicted
with `paper-writing`'s declaration that they were "mandatory submission gates."
This contract resolves the conflict: child = always emit; parent = decides
blocking based on assurance level.

## Examples

### Theory paper, beast effort
```
— effort: beast    (implies assurance: submission)
```
- `proof-checker` runs, audits theorems → `PASS` or `WARN` or `FAIL`
- `paper-claim-audit` runs, finds numbers → `PASS`
- `citation-audit` runs, audits refs → `PASS`
- Verifier: all green
- Final Report: `submission-ready: yes`

### Position paper (no theorems, no numbers, no experiments), beast effort
```
— effort: beast    (implies assurance: submission)
```
- `proof-checker` invoked → no theorems found → emits `NOT_APPLICABLE`
- `paper-claim-audit` invoked → no numeric claims → emits `NOT_APPLICABLE`
- `citation-audit` invoked → audits refs → `PASS`
- Verifier: all green (NOT_APPLICABLE is not blocking)
- Final Report: `submission-ready: yes` with note "no theorems / no numeric claims to audit"

### Empirical paper missing raw results, beast effort
```
— effort: beast
```
- `proof-checker` → `NOT_APPLICABLE`
- `paper-claim-audit` invoked → finds claims like `accuracy = 89.2%` but
  `results/` is empty → emits `BLOCKED` with reason_code `no_raw_evidence`
- `citation-audit` → `PASS`
- Verifier: exit 1 (BLOCKED is submission-blocking)
- Final Report: **refuses to finalize**; surfaces "Mandatory audit BLOCKED:
  paper-claim-audit cannot verify numeric claims — no raw result files found.
  Add results/ or downgrade to `— assurance: draft`."

### Stale audit (user edited paper after running audits)
- User runs `/paper-writing` at beast → all audits PASS, files written
- User edits `sec/5.evidence.tex` to change a number
- User reruns the verifier (or re-finalizes)
- Verifier rehashes → `audited_input_hashes` mismatch → `STALE` flag → exit 1
- Final Report: refuses; instructs user to rerun `paper-claim-audit` and
  `citation-audit` before re-finalizing.

## Backward Compatibility

- Users on `effort: balanced` (default) get `assurance: draft` — **identical
  current behavior, no breakage**.
- Users explicitly using `effort: max` or `effort: beast` automatically get
  `assurance: submission` — matching their intent.
- Users wanting the old "beast = depth only, no audit enforcement" can pass
  `— effort: beast, assurance: draft` (explicit override). This combination is
  legal but discouraged for actual submissions.

## See Also

- `effort-contract.md` — depth/cost axis (separate concern)
- `review-tracing.md` — trace artifact protocol (referenced by `trace_path`)
- `reviewer-independence.md` — cross-model review invariant
- `tools/verify_paper_audits.sh` — external verifier implementation
