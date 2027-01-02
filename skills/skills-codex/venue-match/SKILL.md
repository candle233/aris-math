---
name: venue-match
description: "Content-driven target journal and venue recommendation for math, optimization, probability, finance, statistics, theoretical ML, analysis, and PDE papers. Produces a tiered shortlist (stretch / target / safe) grounded in manuscript content and closest prior-work venues, and persists `.aris/venue.json` only after explicit human confirmation. Trigger when user says \"选刊\", \"推荐期刊\", \"投哪个期刊\", \"适合发哪个期刊\", \"match journal\", \"recommend venue\", \"select journal\", or \"target journal\"."
argument-hint: "[manuscript-or-narrative-or-topic] [— domain: <opt|prob|fin|stat-ml|analysis-pde|all>] [— mode: interactive|advisory]"
allowed-tools: Bash(*), Read, Write, Edit, Grep, Glob, Skill, WebSearch, WebFetch
---

# Venue Match: Content-Driven Journal Selection

Recommend **3–5 tiered target journals/venues** (Stretch / Target / Safe) matched
to the manuscript's mathematical substance, evidence profile, and closest
published prior work — then wait for the user's decision before binding any
downstream writing template or reviewer persona.

> **Hard invariant:** Never silently pick a venue or write `.aris/venue.json`
> without explicit human confirmation. `venue_match.py write-choice` enforces
> `--confirmed-by-human` and refuses to run otherwise.

## Inputs & Mode

- **`manuscript-or-narrative-or-topic`** — path to `NARRATIVE_REPORT.md`,
  `refine-logs/FINAL_PROPOSAL.md`, `PAPER_PLAN.md`, `PROOF_PACKAGE.md`,
  `paper/*.tex`, or a plain-text description of the theorem/problem/results.
- **`— domain:`** — optional filter/hint (`opt`, `prob`, `fin`, `stat-ml`,
  `analysis-pde`, or `all`). Default: infer from content.
- **`— mode: interactive | advisory`** — default `interactive`.
  - `interactive`: present the shortlist and ask the user to select (or name a
    custom journal), then persist `.aris/venue.json` only after the user replies.
  - `advisory`: generate `VENUE_RECOMMENDATION.md` + `VENUE_RECOMMENDATION.json`
    and **stop without writing `.aris/venue.json`** (used by `$research-pipeline`
    under `AUTO_PROCEED=true`).

## Helper Resolution

Resolve `venue_match.py` from the installed Codex skill directory first, then
`$ARIS_REPO`:

```bash
if [ -z "${ARIS_REPO:-}" ] && [ -f .aris/installed-skills-codex.txt ]; then
    ARIS_REPO=$(awk -F'\t' '$1=="repo_root"{print $2; exit}' .aris/installed-skills-codex.txt 2>/dev/null) || true
fi
if [ -z "${ARIS_REPO:-}" ] && [ -f "$HOME/.aris/repo" ]; then
    ARIS_REPO=$(cat "$HOME/.aris/repo" 2>/dev/null) || true
fi
VENUE_HELPER="${CODEX_SKILL_DIR:-}/scripts/venue_match.py"
[ -f "$VENUE_HELPER" ] || { [ -n "${ARIS_REPO:-}" ] && VENUE_HELPER="$ARIS_REPO/skills/skills-codex/venue-match/scripts/venue_match.py"; }
[ -f "$VENUE_HELPER" ] || VENUE_HELPER="$HOME/.codex/skills/venue-match/scripts/venue_match.py"
[ -f "$VENUE_HELPER" ] || {
  echo "ERROR: venue_match.py not found." >&2
  exit 1
}
```

Use `python` on Windows if `python3` is unavailable.

Canonical catalog reference: [`../shared-references/math-journal-catalog.md`](../shared-references/math-journal-catalog.md).
Structured database: [`references/journals.json`](references/journals.json).

## 6-Phase Workflow

### Phase 1: Content Profiling

Read available project artifacts (`NARRATIVE_REPORT.md`,
`refine-logs/FINAL_PROPOSAL.md`, `PAPER_PLAN.md`, `PROOF_PACKAGE.md`,
`paper/*.tex`, or the user's description). Extract a compact profile:

- **`paper_type`**: exactly one of:
  - `pure_theory` (definitions, theorems, proofs, counterexamples; no required numerics)
  - `theory_numerics` (theorems + illustrative numerical experiments / PDE or algorithm verification)
  - `theory_empirical` (substantial theory paired with ML/data/real-world experiments)
  - `method_empirical` (primarily algorithmic/empirical contribution with benchmarks)
- **Primary & secondary domain(s)**: from `optimization_or`,
  `prob_stoch_finance`, `stat_ml_compmath`, `analysis_pde_pure`, `ml_conf_ieee`.
- **Technical depth & scope**: main theorem class, proof techniques, sharpness /
  lower bounds, estimated page count in journal format.
- **5–10 technical keywords** (exact subtopic terms, e.g., `martingale optimal
  transport`, `KL property`, `nonconvex optimization`, `regularity`, `minimax`).

### Phase 2: Empirical Prior-Work Venue Signal

1. Search for local `.bib` files (`references.bib`, `paper/*.bib`),
   `research-wiki/papers/`, and `idea-stage/IDEA_REPORT.md`.
2. Run the deterministic BibTeX venue extractor on any local `.bib` files:
   ```bash
   python3 "$VENUE_HELPER" extract-bib-venues <bib-files...>
   ```
   arXiv and preprint entries are separated into `total_preprints` and excluded
   from target-venue frequency counts.
3. If fewer than **10** published refereed venues are found locally, call
   `$research-lit` (preferring OpenAlex / Semantic Scholar / Sci-Bot) to find
   15–25 closest recent published works and tally their refereed venues
   (never count arXiv-only preprints as target venues, and never fabricate titles
   or venues).

### Phase 3: Deterministic Scoring & Tiered Curation

Run the deterministic scorer to obtain an auditable ranking baseline:

```bash
python3 "$VENUE_HELPER" score \
  --paper-type <pure_theory|theory_numerics|theory_empirical|method_empirical> \
  --domains <primary[,secondary]> \
  --keywords "<kw1,kw2,...>" \
  --bib-venues-json '<json-path-or-object>' \
  --top 10
```

Cross-check the output against
[`../shared-references/math-journal-catalog.md`](../shared-references/math-journal-catalog.md):

- Curate **3–5 candidates** organized into:
  - **Stretch (冲刺)**: flagship / ultra-selective fit
  - **Target (匹配)**: primary domain & evidence-profile match
  - **Safe / Fast-Track (保底/快发)**: realistic strong specialist or flexible-scope option
- Include ML venues (`JMLR`, `TMLR`, `NeurIPS`, `ICML`, `ICLR`) **when** the
  `paper_type` and prior-work distribution warrant it.
- Never force a mismatched venue (e.g., do not recommend an empirical ML
  conference for a pure PDE theorem paper, or *Annals of Mathematics* for an
  applied benchmark paper).

### Phase 4: Fit, Editorial Bar & Gap Analysis

For each shortlisted candidate, document:

1. **Why it fits**: domain match, keyword overlap, and empirical-expectation alignment.
2. **Closest prior work published there**: cite only **verified** papers from
   Phase 2 (mark "none observed in local corpus" if zero hits).
3. **Editorial bar & desk-reject triggers**: blinding (`single-blind` vs.
   `double-blind`), MSC 2020/ORMS requirement, typical page norm, and top risks.
4. **Template & persona binding**: exact `venue_code`, `template` filename in
   `skills/skills-codex/paper-write/templates/`, and `reviewer_persona`.
5. **Concrete manuscript adjustments**: e.g., add numerical sanity section for
   `SIOPT`/`COAP`, sharpen financial interpretation for `FINSTOCH`/`MATHFIN`,
   anonymize PDF for `OR`/`TMLR`, add lower bound for `AOS`/`MATHPROG`, or
   tighten to 8–9 pp. for `ICML`/`NeurIPS`/`ICLR`.

### Phase 5: Emit Recommendation Artifacts

Write both files inside the project directory:

- **`VENUE_RECOMMENDATION.md`** — readable profile summary, prior-work venue
  distribution table (published vs. preprints counted separately), tiered 3–5
  journal comparison table, per-journal fit/gap cards, and exact command to
  confirm & proceed.
- **`VENUE_RECOMMENDATION.json`** — structured record containing `profile`,
  `bib_venue_signal`, `scorer_output`, `shortlist` (3–5 entries), and
  `"confirmed_by_human": false`.

### Phase 6: Human Confirmation Gate (HARD INVARIANT)

- **If `mode: advisory`**: print a concise summary pointing to
  `VENUE_RECOMMENDATION.md`, state that **no venue was bound**, and **stop
  without writing `.aris/venue.json`**.
- **If `mode: interactive`** (default): present the tiered comparison table and
  explicitly ask the user to choose one candidate (or name a custom journal +
  publisher family). End the turn and wait for the user's reply.
- **Only after the user explicitly selects a venue**, persist the choice:
  ```bash
  python3 "$VENUE_HELPER" write-choice "<project-dir>" "<VENUE_CODE>" \
    --confirmed-by-human \
    --rationale "<concise rationale>"
  ```
  For a journal outside `journals.json`, also pass `--custom-name "<Full Name>"`,
  `--template "<ams_math.tex|siam_journal.tex|springer_math.tex|elsevier_math.tex|ims_journal.tex|informs_journal.tex|jmlr.tex|tmlr.tex>"`,
  `--blinding <single-blind|double-blind>`, and `--reviewer-persona <persona>`.

  Then report the persisted `.aris/venue.json` path and the ready-to-run next
  command (e.g., `$paper-writing "NARRATIVE_REPORT.md" — venue: SIOPT`).
