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
   - Discrete vs continuous time; adapted vs predictable; right-continuous completed filtration (usual conditions); true martingale vs local martingale (check integrability and preservation of expectation at the horizon in question).
3. **Measure & integrability gaps**:
   - Girsanov change of measure requires Novikov/Kazamaki/uniform-integrability verification to rule out strict local martingales.
   - Interchange of limit/expectation/differentiation requires DCT/MCT/uniform integrability or local dominating integrable function.
4. **Optimization & infinite-dimensional mismatches**:
   - Finite-dimensional $\mathbb{R}^n$ vs Banach/Hilbert space (weak compactness, reflexive space, Fréchet vs Gâteaux differentiability).
   - Check the constraint qualification for the specific KKT theorem. On a convex feasible set, strict convexity gives **at most one** minimizer. Prove existence separately. For example, $e^x$ is strictly convex on $\mathbb{R}$ and never attains its infimum of zero.
   - Uniqueness of dual multipliers and differentiability of the solution map each need separate arguments.
   - Strong duality ≠ dual attainment.
5. **Financial friction & information mismatches**:
   - Frictionless / zero transaction cost vs proportional or fixed costs; complete vs incomplete markets; changed filtration/observation sets invalidate prior admissibility and arbitrage witnesses.

## 3. Bind each condition before comparing its strength

Inspect `conditions` in `get`. Compare only premises. Check polarity and read the surrounding source at the recorded offsets. A theorem concluding strict convexity from strong convexity requires strong convexity alone in that implication.

For a premise “Suppose $f_n$ converges pointwise to $f$ on $K$”, give the exact subject, limit and domain as extracted. For example, use the following model input only when uniform convergence on that same set has been established.

```json
{"uniform_convergence":{"status":"satisfied","subject":"f_n","limit":"f","scope":"K"}}
```

Uniform convergence implies pointwise convergence with the same sequence, limit and domain. Strict local martingales are local martingales in the same setting. Strong convexity implies strict convexity, and strict convexity implies convexity, with the same function and convex domain. Reverse implications require separate evidence. The matcher checks literal bindings and cannot certify the mathematical identification of symbols, spaces or filtrations. Use arrays of bound facts for repeated predicates. Missing or conflicting bindings need review.

A proof body citation gives a reference or dependency. Only an explicit, unambiguous proof heading can supply a `proves` edge. Review orphan proofs and possible implicit targets in context.

## 4. Verdicts

- `INAPPLICABLE` blocks direct use after an explicit conflict or an attempted upgrade from a pointwise constant to a uniform one.
- `MANUAL_CHECK_REQUIRED` flags ambiguous text, unresolved bindings, other quantifier differences, stale sources or missing predicates. Review `manual_checks`, the original text and any open obligations.
- `CONDITIONAL_MISSING_OBLIGATIONS`: no conflicts, but one or more predicates remain unproved. List exact proof obligations.
- `CANDIDATE_APPLICABLE_NEEDS_SOURCE_CHECK`: all extracted predicates match, still requires `verify-source` and human/reviewer confirmation of unextracted side conditions.
- `proof_verdict` is **always `null`** in RAG outputs.
