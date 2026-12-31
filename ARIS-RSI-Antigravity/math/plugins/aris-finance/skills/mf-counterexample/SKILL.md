---
name: mf-counterexample
description: "Search for financial counterexamples and isolate necessary assumptions. Use for 套利反例、假设最小化、模型退化、极端成本或信息变化。"
---

# 构造金融反例

Use the researcher's language. Preserve the exact model version and all unresolved obligations.

1. Quantify the original claim. Write its precise negation and a checklist of premises. A witness needs all premises in the original model and a violated conclusion. A model with altered premises addresses a different claim.
2. Minimize states, dates and assets before varying one of observation, constraints, friction, supply, tail behavior or dependence at a time. Register each perturbation as a new context and record which theorem changes.
3. For a no-arbitrage challenge in the finite fixture, test long/short positions confined to one observable cell. If a witness is found, recheck holdings in the admissibility workflow, zero initial cost, nonnegative wealth in every supported state and strictly positive probability of gain.
4. Compare the F0 and F1 models. Never report the F1 witness as an arbitrage in F0. Search exhaustion, compiler failure and missing data are unresolved outcomes.

Return the exact challenged claim, witness or search domain, original assumptions satisfied, failing conclusion, and next minimal modification. A counterexample to no-arbitrage is distinct from the feasibility of one given strategy.

## Reproduce the local check

Resolve [the helper](../../scripts/finance.py) and [the synthetic input](../../examples/f1.json) relative to this SKILL.md. With `PLUGIN` set to the absolute plugin directory two levels above this skill directory, run the following from the project.

```bash
python3 "$PLUGIN/scripts/finance.py" counterexample "$PLUGIN/examples/f1.json"
```

For research input, substitute a project-owned JSON path only if the assumptions match. Otherwise use the mathematical workflow above and state what remains uncomputed. Read the JSON status even on nonzero exit. Code 1 means an adverse finding, 2 an input error. Store evidence in the research project, never the plugin cache. Keep `proof_verdict` unset. Do not manufacture observations or approvals.
