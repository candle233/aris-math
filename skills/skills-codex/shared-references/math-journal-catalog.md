# Math & Theory Journal Catalog & Reviewer Persona Routing

Single canonical reference for mathematical, optimization, operations research,
probability, mathematical finance, statistical/ML theory, computational math,
analysis, and PDE publication targets in `aris-math`.

Consulted by `/venue-match`, `/paper-plan`, `/paper-write`, `/paper-compile`,
`/paper-writing`, `/resubmit-pipeline`, `/rebuttal`, `/auto-review-loop`,
`/research-refine`, `/research-review`, `/auto-paper-improvement-loop`, and
`/kill-argument`.

Machine-readable mirror: [`../venue-match/references/journals.json`](../venue-match/references/journals.json).

---

## 1. Publisher-Family Generic Venue Codes (8 codes)

Use these generic codes for any journal published under the corresponding house
template (including specialist journals not listed in Section 2).

| Code | Template (`skills/paper-write/templates/`) | Document Class | Default Blinding | Typical Length | Bib Style | MSC 2020 | Keywords |
|---|---|---|---|---|---|---|---|
| `AMS_MATH` | `ams_math.tex` | `amsart` (native TeX Live) | single-blind | flexible (15–45 pp.) | `amsplain` / `plainnat` | Required | Required |
| `SIAM_JOURNAL` | `siam_journal.tex` | `siamart220329` | single-blind | flexible (~20–35 pp.) | `siamplain` | Required | Required |
| `SPRINGER_MATH` | `springer_math.tex` | `sn-jnl` | single-blind default | flexible (~20–40 pp.) | `sn-mathphys-num` / `sn-basic` | Required | Required |
| `ELSEVIER_MATH` | `elsevier_math.tex` | `elsarticle` (native TeX Live) | single-blind default | flexible (~20–40 pp.) | `elsarticle-num` / `elsarticle-harv` | Required | Required |
| `IMS_JOURNAL` | `ims_journal.tex` | `imsart` | single-blind default (verify portal!) | flexible (~20–35 pp.) | `imsart-number` / `imsart-nameyear` | Required | Required |
| `INFORMS_JOURNAL` | `informs_journal.tex` | `informs3` / `informs4` | **varies**: `MOR` single-blind (`[moor,nonblindrev]`); `OR` **double-blind** (`[opre,blindrev]`) | `MOR` flexible; `OR` ~32 pp. guideline | `informs2014` (`natbib`) | MSC/ORMS Required | Required |
| `JMLR` | `jmlr.tex` | `article` + `jmlr2e` | single-blind | flexible (~20–50 pp.) | `natbib` author-year (`plainnat` / JMLR style) | Optional | Required |
| `TMLR` | `tmlr.tex` | `article` + `tmlr` | **double-blind** (OpenReview) | flexible | `tmlr` (`natbib`) | Optional | Optional |

> **Class-collision rule:** Do **not** load `amsthm` or redefine `theorem`,
> `lemma`, `proposition`, `corollary`, or `definition` under `siamart220329` or
> `jmlr2e`. Both classes define those environments natively.

> **Local drafting fallback:** When publisher-only classes (`siamart220329.cls`,
> `sn-jnl.cls`, `imsart.cls`, `informs3.cls`, `jmlr2e.sty`, `tmlr.sty`) are not
> installed locally, use the commented `amsart`/`article` fallback header in
> each template for drafting and switch back before final portal submission.

---

## 2. Named Flagship Journal Shorthands (33 journals across 5 domains)

Tier key: `flagship` = top-tier / stretch, `top_field` = premier field journal /
target, `strong_specialist` = strong specialist / safe or fast-track option.
Empirical bar key: `none` = pure proof, `optional_illustrative` = theory-first
with optional toy/numerical illustration, `expected` = theory + meaningful
computational/empirical validation, `required` = substantial empirical evaluation.

### 2.1 Optimization & Operations Research (7)

| Code | Full Name | Publisher Template | Tier | Blinding | Typical Length | Empirical Bar | Primary Scope & Desk-Reject Triggers |
|---|---|---|---|---|---|---|---|
| `MATHPROG` | *Mathematical Programming* | `springer_math.tex` | `flagship` | single-blind | ~25–40 pp. | `optional_illustrative` | Deep continuous/discrete/stochastic optimization theory & algorithms (Series A) or computational/applied studies (Series B). Desk reject: incremental tweaks to standard rates, weak/unrealistic assumptions, missing comparison to state-of-the-art bounds. |
| `SIOPT` | *SIAM Journal on Optimization* | `siam_journal.tex` | `flagship` | single-blind | ~20–30 pp. | `expected` | Rigorous optimization theory, complexity, variational analysis, first-/second-order & stochastic algorithms. Desk reject: purely heuristic methods, unproved convergence claims, no numerical sanity test for algorithmic papers. |
| `MOR` | *Mathematics of Operations Research* | `informs_journal.tex` | `flagship` | single-blind | ~20–35 pp. | `none` | Foundations of OR: optimization, game theory, stochastic models, queueing, online/bandit/RL theory, MDP. Desk reject: application-only papers lacking substantial mathematical depth. |
| `OR` | *Operations Research* | `informs_journal.tex` | `flagship` | **double-blind** | ~32 pp. guideline | `expected` | High-impact OR methodology + substantive managerial/operational relevance across optimization, stochastics, revenue management, ML+OR. Desk reject: non-anonymized PDF, narrow technical lemma without OR impact, weak empirical/policy insight. |
| `JOTA` | *Journal of Optimization Theory and Applications* | `springer_math.tex` | `strong_specialist` | single-blind | ~15–28 pp. | `optional_illustrative` | Broad continuous/variational/optimal-control/multiobjective optimization theory and methods. Desk reject: routine modifications of known iterations without clear analytical or numerical gain. |
| `COAP` | *Computational Optimization and Applications* | `springer_math.tex` | `strong_specialist` | single-blind | ~18–30 pp. | `expected` | Algorithms, convergence theory, reproducible computational experiments, and software benchmarks. Desk reject: theory without computational experiments or poorly benchmarked heuristics. |
| `OMS` | *Optimization Methods and Software* | `ams_math.tex` | `strong_specialist` | single-blind | ~18–30 pp. | `expected` | Practical optimization algorithms, numerical linear algebra interfaces, open-source software, and reproducible benchmarking (Taylor & Francis; draft via `ams_math.tex` or publisher template). Desk reject: purely theoretical paper with no algorithmic/software relevance. |

### 2.2 Probability, Stochastic Analysis & Mathematical Finance (7)

| Code | Full Name | Publisher Template | Tier | Blinding | Typical Length | Empirical Bar | Primary Scope & Desk-Reject Triggers |
|---|---|---|---|---|---|---|---|
| `AOP` | *The Annals of Probability* | `ims_journal.tex` | `flagship` | single-blind | ~25–45 pp. | `none` | Deep pure probability theory: SPDEs, Markov processes, random matrices, percolation, large deviations, stochastic analysis. Desk reject: insufficient theoretical breakthrough or purely applied/numerical focus. |
| `AAP` | *The Annals of Applied Probability* | `ims_journal.tex` | `flagship` | single-blind | ~25–40 pp. | `none` | Rigorous probability driven by applications: stochastic control, interacting particles, queueing, mathematical finance, MCMC/sampling theory. Desk reject: heuristic modeling or insufficient probabilistic rigor. |
| `SPA` | *Stochastic Processes and their Applications* | `elsevier_math.tex` | `top_field` | single-blind | ~20–35 pp. | `none` | Stochastic calculus, SDEs/BSDEs, ergodic theory, branching/Lévy processes, mean-field games, applied probability. Desk reject: routine extensions of standard SDE estimates without structural novelty. |
| `PTRF` | *Probability Theory and Related Fields* | `springer_math.tex` | `flagship` | single-blind | ~25–45 pp. | `none` | Broad high-depth probability theory and connections to analysis, statistical physics, geometry, and combinatorics. Desk reject: modest incremental progress or missing full rigorous arguments. |
| `FINSTOCH` | *Finance and Stochastics* | `springer_math.tex` | `flagship` | single-blind | ~25–40 pp. | `optional_illustrative` | Flagship rigorous mathematical finance: arbitrage theory, stochastic control, optimal transport/MOT, rough volatility, mean-field games. Desk reject: empirical finance without new theorems, or finance gloss without genuine stochastic rigor. |
| `SIFIN` | *SIAM Journal on Financial Mathematics* | `siam_journal.tex` | `top_field` | single-blind | ~20–35 pp. | `optional_illustrative` | Mathematical modeling, analysis, PDE/BSDE, and computation in finance (hedging, market microstructure, systemic risk, numerical pricing). Desk reject: purely econometric studies or non-rigorous heuristics. |
| `MATHFIN` | *Mathematical Finance* | `ams_math.tex` | `top_field` | single-blind | ~20–35 pp. | `optional_illustrative` | Quantitative & mathematical finance balancing rigorous theory and economic/financial relevance (Wiley; draft via `ams_math.tex` or publisher template). Desk reject: disconnected technical exercise without financial interpretation. |

### 2.3 Theoretical ML, Statistics & Computational Math (9)

| Code | Full Name | Publisher Template | Tier | Blinding | Typical Length | Empirical Bar | Primary Scope & Desk-Reject Triggers |
|---|---|---|---|---|---|---|---|
| `JMLR` | *Journal of Machine Learning Research* | `jmlr.tex` | `flagship` | single-blind | ~25–50 pp. | `expected` | Full-length foundational ML papers spanning learning theory, optimization, probabilistic modeling, RL, and large-scale empirical studies. Desk reject: minor conference delta without expanded theory/analysis/experiments. |
| `TMLR` | *Transactions on Machine Learning Research* | `tmlr.tex` | `top_field` | **double-blind** | flexible | `expected` | Evaluates **claims supported by clear evidence** and audience interest rather than novelty threshold. Desk reject: non-anonymized submission, unsupported claims, inadequate reproducibility details. |
| `AOS` | *The Annals of Statistics* | `ims_journal.tex` | `flagship` | single-blind | ~25–40 pp. | `optional_illustrative` | Flagship mathematical statistics: minimax theory, high-dimensional inference, causal/nonparametric/Bayesian theory. Desk reject: simulation-only papers or weak rate/optimality theory. |
| `BERNOULLI` | *Bernoulli* | `ims_journal.tex` | `top_field` | single-blind | ~20–35 pp. | `optional_illustrative` | Mathematical statistics and probability theory (IMS/Bernoulli Society). Desk reject: applied case studies without strong theoretical contribution. |
| `FOCM` | *Foundations of Computational Mathematics* | `springer_math.tex` | `flagship` | single-blind | ~25–45 pp. | `optional_illustrative` | Deep mathematics underlying computation: approximation theory, optimization geometry, randomized numerical linear algebra, information-based complexity, PDE/ODE discretization. Desk reject: heuristic algorithms lacking deep foundational analysis. |
| `SIMODS` | *SIAM Journal on Mathematics of Data Science* | `siam_journal.tex` | `top_field` | single-blind | ~20–32 pp. | `expected` | Rigorous mathematical, statistical, and computational foundations of data science, ML, graphs, and signal processing. Desk reject: pure ML benchmarking without mathematical insight, or overly narrow theorem disconnected from data science. |
| `SINUM` | *SIAM Journal on Numerical Analysis* | `siam_journal.tex` | `flagship` | single-blind | ~20–32 pp. | `optional_illustrative` | Numerical PDE/ODE/SDE analysis, stability, convergence order, adaptivity, inverse problems, scientific computing theory. Desk reject: numerical tests without rigorous error/stability proof. |
| `NUMMATH` | *Numerische Mathematik* | `springer_math.tex` | `flagship` | single-blind | ~20–35 pp. | `optional_illustrative` | High-rigor numerical analysis across PDEs, optimization, eigenvalue problems, quadrature, and randomized numerical methods. Desk reject: insufficient analytical rigor in error or stability bounds. |
| `MCOM` | *Mathematics of Computation* | `ams_math.tex` | `top_field` | single-blind | ~20–35 pp. | `optional_illustrative` | Numerical analysis, computational PDEs, discrete/number-theoretic/algebraic computation with full proofs (AMS). Desk reject: engineering implementation without rigorous mathematical analysis. |

### 2.4 Analysis, PDE & Pure Mathematics (10)

| Code | Full Name | Publisher Template | Tier | Blinding | Typical Length | Empirical Bar | Primary Scope & Desk-Reject Triggers |
|---|---|---|---|---|---|---|---|
| `SIMA` | *SIAM Journal on Mathematical Analysis* | `siam_journal.tex` | `top_field` | single-blind | ~20–35 pp. | `none` | Rigorous PDE, functional analysis, calculus of variations, optimal transport, dynamical systems, and asymptotic analysis. Desk reject: formal asymptotics or numerical-only studies. |
| `CPAM` | *Communications on Pure and Applied Mathematics* | `ams_math.tex` | `flagship` | single-blind | ~25–55 pp. | `none` | Ultra-selective pure/applied analysis, PDEs, mathematical physics, probability, and geometric analysis (Wiley/Courant; draft via `ams_math.tex`). Desk reject: incremental progress rather than a major conceptual/technical advance. |
| `JFA` | *Journal of Functional Analysis* | `elsevier_math.tex` | `top_field` | single-blind | ~20–40 pp. | `none` | Functional analysis, operator theory, harmonic/geometric analysis, PDEs, semigroup theory, spectral theory. Desk reject: routine applications of standard functional theorems without new insight. |
| `ARMA` | *Archive for Rational Mechanics and Analysis* | `springer_math.tex` | `flagship` | single-blind | ~25–50 pp. | `none` | Rigorous continuum mechanics, nonlinear PDEs, calculus of variations, optimal transport, kinetic theory, fluid/solid mechanics. Desk reject: formal derivations without full rigorous analysis. |
| `CVPDE` | *Calculus of Variations and Partial Differential Equations* | `springer_math.tex` | `top_field` | single-blind | ~20–40 pp. | `none` | Variational problems, regularity theory, geometric flows, minimal surfaces, elliptic/parabolic PDEs, optimal transport. Desk reject: standard existence proofs lacking novelty or sharp regularity. |
| `INVENT` | *Inventiones Mathematicae* | `springer_math.tex` | `flagship` | single-blind | ~30–80 pp. | `none` | Top-4 pure mathematics journal across all core areas. Desk reject: anything short of a landmark breakthrough of broad mathematical significance. |
| `ANNALS` | *Annals of Mathematics* | `ams_math.tex` | `flagship` | single-blind | ~30–100+ pp. | `none` | Top-4 pure mathematics journal; highest selectivity in mathematics. Desk reject: specialized results without major structural breakthroughs resolving central questions. |
| `JAMS` | *Journal of the American Mathematical Society* | `ams_math.tex` | `flagship` | single-blind | ~25–80 pp. | `none` | Top-4 pure mathematics journal publishing decisive advances across all branches of mathematics. Desk reject: incremental or narrowly specialized advances. |
| `TAMS` | *Transactions of the American Mathematical Society* | `ams_math.tex` | `top_field` | single-blind | ~15–40 pp. | `none` | Long-form rigorous pure mathematics across analysis, PDE, probability, topology, algebra, and geometry. Desk reject: overly short/preliminary notes (use *Proc. AMS*) or incremental variants. |
| `SICON` | *SIAM Journal on Control and Optimization* | `siam_journal.tex` | `top_field` | single-blind | ~20–32 pp. | `optional_illustrative` | Mathematical control theory, stochastic/optimal control, PDE control, differential games, mean-field control, stabilization. Desk reject: unproved engineering heuristics or purely simulated controllers. |

> **Note:** For ML/CS conferences and IEEE venues (`ICLR`, `NeurIPS`, `ICML`,
> `CVPR`, `ACL`, `AAAI`, `ACM`, `IEEE_JOURNAL`, `IEEE_CONF`), see
> [`venue-checklists.md`](venue-checklists.md) and
> [`../venue-match/references/journals.json`](../venue-match/references/journals.json).

---

## 3. Venue Resolution Precedence & `.aris/venue.json` Contract

All venue-aware skills resolve the active venue in strict order:

1. **Explicit inline override**: `— venue: <CODE>` (or `— target-venue: <CODE>` in `/resubmit-pipeline`).
2. **Project-pinned human choice**: `.aris/venue.json` with `"confirmed_by_human": true`.
3. **Skill default** — **except** `/research-pipeline`, which **never guesses** a venue (missing venue triggers `/venue-match` in `interactive` mode if `AUTO_PROCEED=false`, or `advisory` mode + defer Stage 5 if `AUTO_PROCEED=true`).

Canonical `.aris/venue.json` schema (written **only** by `venue_match.py write-choice ... --confirmed-by-human`):

```json
{
  "venue_code": "SIOPT",
  "full_name": "SIAM Journal on Optimization",
  "template": "siam_journal.tex",
  "blinding": "single-blind",
  "reviewer_persona": "optimization_or",
  "page_limit_hard": null,
  "refs_in_limit": false,
  "confirmed_by_human": true,
  "confirmed_at": "2027-01-02T00:00:00Z",
  "rationale": "Strong convergence-rate contribution matching closest prior work in SIOPT and Math. Program."
}
```

---

## 4. Dynamic Reviewer Persona Routing (5 Domain Rubrics)

Replace hardcoded "senior ML reviewer (NeurIPS/ICML level)" prompts with the
persona matching the resolved venue (falling back to domain inference from the
manuscript when venue is unset, and to `ml_conf_ieee` only for ML/CS papers).

| Persona Key | Venues | Referee Role & Primary Evaluation Criteria | Non-Applicable Demands to Avoid |
|---|---|---|---|
| `analysis_pde_pure` | `ANNALS`, `INVENT`, `JAMS`, `TAMS`, `CPAM`, `SIMA`, `JFA`, `ARMA`, `CVPDE`, `SICON`, `AMS_MATH` | Senior mathematics referee for `[VENUE]`: theorem depth & originality, complete proof rigor (quantifiers, measurability, regularity, compactness, limit interchanges), sharp hypotheses, boundary/degenerate cases, counterexamples or sharpness remarks, clear positioning against canonical literature. | Do **not** demand GPU experiments, ablation tables, datasets, SOTA leaderboards, or LLM/foundation-model baselines. |
| `optimization_or` | `MATHPROG`, `SIOPT`, `MOR`, `OR`, `JOTA`, `COAP`, `OMS`, `INFORMS_JOURNAL` | Senior referee for `[VENUE]` (optimization & operations research): tightness of complexity/convergence rates and lower bounds, realism and necessity of standing assumptions (convexity, PL/KL, Lipschitz/smoothness, LICQ/MFCQ, Slater), algorithmic novelty vs. known templates, rate-comparison table vs. prior work, and meaningful numerical validation where the venue expects it (`SIOPT`, `COAP`, `OR`, `OMS`). | Do **not** force deep-learning benchmarks or foundation-model comparisons when the paper studies mathematical optimization or OR theory. |
| `prob_stoch_finance` | `AOP`, `AAP`, `SPA`, `PTRF`, `FINSTOCH`, `SIFIN`, `MATHFIN`, `IMS_JOURNAL` | Senior referee for `[VENUE]` (probability, stochastic analysis & mathematical finance): measurability, filtration/adaptedness, stopping-time legality, integrability/Novikov/uniform-integrability/domination conditions, SDE/BSDE/SPDE well-posedness and uniqueness, martingale/no-arbitrage/duality rigor, financial or probabilistic insight, and calibration/numerics only where expected (`SIFIN`, `MATHFIN`). | Do **not** demand ML benchmarks or ignore measure-theoretic side conditions and null-set exceptions. |
| `stat_ml_compmath` | `JMLR`, `TMLR`, `AOS`, `BERNOULLI`, `FOCM`, `SIMODS`, `SINUM`, `NUMMATH`, `MCOM` | Senior referee for `[VENUE]` (theoretical ML, mathematical statistics & computational math): minimax optimality & lower bounds, explicit dimension/sample-size/constant dependence, finite-sample vs. asymptotic regime clarity, numerical stability & discretization error (`SINUM`, `NUMMATH`, `MCOM`, `FOCM`), reproducibility & transparent evidence. **For `TMLR`**: judge whether claims are supported by clear evidence and audience interest, **not** novelty hype. | Do **not** treat a theory/numerical-analysis paper as defective for lacking large-scale foundation-model runs; for `AOS`/`BERNOULLI`/`SINUM`/`NUMMATH`/`MCOM`, illustrative simulations suffice when theorems dominate. |
| `ml_conf_ieee` | `ICLR`, `NeurIPS`, `ICML`, `CVPR`, `ACL`, `AAAI`, `ACM`, `IEEE_JOURNAL`, `IEEE_CONF` | Senior ML/engineering reviewer for `[VENUE]`: problem novelty, empirical rigor, fair baselines, ablations, error bars/uncertainty reporting, reproducibility, compute disclosure, and venue-specific policy compliance (NeurIPS checklist, ICML Broader Impact, IEEE total page count incl. refs). | Do **not** waive required empirical baselines, statistical reporting, or anonymity rules on double-blind conferences. |
