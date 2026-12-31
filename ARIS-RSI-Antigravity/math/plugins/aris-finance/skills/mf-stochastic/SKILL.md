---
name: mf-stochastic
description: "Audit stochastic calculus, filtrations, conditional expectations and measure changes. Use for 随机积分、适应性、鞅、停时、测度变换与极限交换。"
---

# 审查随机分析证明

Use the researcher's language. Preserve the exact model version and all unresolved obligations.

1. Identify the space, measure, time horizon, filtration, integrator, process versions and each exact equality. Distinguish almost-sure, in-probability, norm and uniform statements.
2. For each step, list the theorem actually used, its hypotheses, the precise supporting line or unresolved obligation. In particular check measurability, predictability where required, integrability, localization, stopping conditions and uniform integrability before removing a localization.
3. For a measure change, identify density, normalization and equivalence on the stated horizon. Separate drift under P from discounted-price conditions under the proposed pricing measure. Check the numeraire explicitly.
4. In the supplied finite model compute groupwise conditional means under P. Compare hidden and revealed states. For continuous time present missing theorem hypotheses and a minimal candidate lemma for formalization. Do not discretize a proof without an approximation theorem.

Report one row per mathematical step with premise, evidence and consequence. `CONDITIONAL_MEANS_COMPUTED` certifies no stochastic integral, measure change or no-arbitrage theorem.

## Reproduce the local check

Resolve [the helper](../../scripts/finance.py) and [the synthetic input](../../examples/f0.json) relative to this SKILL.md. With `PLUGIN` set to the absolute plugin directory two levels above this skill directory, run the following from the project.

```bash
python3 "$PLUGIN/scripts/finance.py" stochastic "$PLUGIN/examples/f0.json"
```

For research input, substitute a project-owned JSON path only if the assumptions match. Otherwise use the mathematical workflow above and state what remains uncomputed. Read the JSON status even on nonzero exit. Code 1 means an adverse finding, 2 an input error. Store evidence in the research project, never the plugin cache. Keep `proof_verdict` unset. Do not manufacture observations or approvals.
