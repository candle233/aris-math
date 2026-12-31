---
name: mf-equilibrium
description: "Audit market-clearing and individual optimality in financial equilibrium models. Use for 市场出清、异质主体、AI 普及、价格形成或均衡存在唯一性。"
---

# 核对候选市场均衡

Use the researcher's language. Preserve the exact model version and all unresolved obligations.

1. Define the equilibrium concept, agents, beliefs, information, price formation, endowments or supply, budgets, outside options and payoff functions. Distinguish price taking from strategic price impact.
2. Derive each best response. Check feasibility, boundary optima, and participation conditions when applicable. Then compare aggregate demand with supply at the very same price and parameters.
3. For the bounded quadratic price-taking fixture, verify the clipped maximizer of (v − p)q − γq²/2 with γ > 0. Run the proposed candidate and the clearing-but-nonoptimal control. Keep individual deviations and aggregate residuals separate.
4. For claims about universal AI adoption, define separately institution survival, turnover, utility, net benchmark excess returns and risk. Specify the counterfactual, balance conditions and whether any trader can unilaterally improve. Label existence, uniqueness, stability and comparative statics as separate obligations.

Report the candidate, all agent deviations, residual and open assumptions. A matched example cannot establish a general equilibrium theorem.

## Reproduce the local check

Resolve [the helper](../../scripts/finance.py) and [the synthetic input](../../examples/market.json) relative to this SKILL.md. With `PLUGIN` set to the absolute plugin directory two levels above this skill directory, run the following from the project.

```bash
python3 "$PLUGIN/scripts/finance.py" equilibrium "$PLUGIN/examples/market.json"
```

For research input, substitute a project-owned JSON path only if the assumptions match. Otherwise use the mathematical workflow above and state what remains uncomputed. Read the JSON status even on nonzero exit. Code 1 means an adverse finding, 2 an input error. Store evidence in the research project, never the plugin cache. Keep `proof_verdict` unset. Do not manufacture observations or approvals.
