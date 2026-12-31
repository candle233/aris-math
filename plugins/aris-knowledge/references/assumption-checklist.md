# Assumption, Quantifier, and Domain Compatibility Checklist

Finding a relevant theorem in external RAG is only step 1. The core value of mathematical RAG is deciding whether that theorem can **legally be applied** to the active model.

## 1. Worked Example — Optional Stopping Theorem

Suppose the active stochastic portfolio optimization model needs to justify $\mathbb{E}[M_\tau] = \mathbb{E}[M_0]$:

| Condition | Active Model | Retrieved Theorem Version | Status |
|-----------|-------------|---------------------------|--------|
| True martingale | Satisfied | Martingale | Matched |
| Stopping time | Satisfied | Stopping time | Matched |
| Bounded stopping time | **Unsatisfied** | Bounded stopping time ($\tau \le N$) | **Conflict (`INAPPLICABLE`)** |
| Uniform integrability | **Unproved** | (Not used in discrete bounded version) | **Missing proof obligation** |
| Time domain | **Continuous time** | **Discrete time** | **Domain conflict (`INAPPLICABLE`)** |

Required decision:
- Report `INAPPLICABLE` — do **not** cite the discrete bounded version (nor Mathlib's discrete bounded `MeasureTheory.Submartingale.expected_stoppedValue_mono`).
- Follow `recommended_queries` to search for a continuous-time, uniformly integrable (or localization + dominated convergence) Optional Stopping Theorem, and log uniform integrability as an explicit open proof obligation.

## 2. High-Frequency Silent Mismatch Traps

Always check these explicitly during `knowledge-verify`:

1. **Quantifier order swaps**:
   - Pointwise $\forall \theta \in K\;\exists C_\theta \ge 0\;\forall h: e_h(\theta) \le C_\theta h$ (`["forall", "exists", "forall"]`)
   - Uniform $\exists C \ge 0\;\forall \theta \in K\;\forall h: e_h(\theta) \le C h$ (`["exists", "forall", "forall"]`)
   - High vector similarity does **not** permit upgrading pointwise to uniform.
2. **Time & filtration mismatches**:
   - Discrete vs continuous time; adapted vs predictable; right-continuous completed filtration (usual conditions); true martingale vs local martingale (strict local martingales fail $\mathbb{E}[M_T] = M_0$).
3. **Measure & integrability gaps**:
   - Girsanov change of measure requires Novikov/Kazamaki/uniform-integrability verification to rule out strict local martingales.
   - Interchange of limit/expectation/differentiation requires DCT/MCT/uniform integrability or local dominating integrable function.
4. **Optimization & infinite-dimensional mismatches**:
   - Finite-dimensional $\mathbb{R}^n$ vs Banach/Hilbert space (weak compactness, reflexive space, Fréchet vs Gâteaux differentiability).
   - KKT necessity requires Constraint Qualification (Slater / LICQ / MFCQ); strict convexity guarantees unique primal minimizer but **not** unique dual multiplier or global differentiability of the solution map (active-set kinks).
   - Strong duality ≠ dual attainment.
5. **Financial friction & information mismatches**:
   - Frictionless / zero transaction cost vs proportional or fixed costs; complete vs incomplete markets; changed filtration/observation sets invalidate prior admissibility and arbitrage witnesses.

## 3. Verdicts

- `INAPPLICABLE`: any explicit conflict, mutually exclusive domain mismatch, or quantifier-order downgrade/upgrade mismatch. Blocks direct application.
- `CONDITIONAL_MISSING_OBLIGATIONS`: no conflicts, but one or more predicates remain unproved. List exact proof obligations.
- `CANDIDATE_APPLICABLE_NEEDS_SOURCE_CHECK`: all extracted predicates match, still requires `verify-source` and human/reviewer confirmation of unextracted side conditions.
- `proof_verdict` is **always `null`** in RAG outputs.
