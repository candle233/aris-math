---
name: mf-model
description: "Specify a versioned mathematical finance model. Use for 数理金融建模、信息结构或市场规则变更，明确交易时序、可用信息、测度及命题范围。"
---

# 登记金融模型

Use the researcher's language. Preserve the exact model version and all unresolved obligations.

1. Extract one falsifiable claim and assign a versioned context and goal. Record missing assumptions as unknown. List states or probability space, filtration, numeraire, physical and pricing measures if relevant, asset dynamics, trading dates, constraints, financing, costs, and the precise quantifiers of the claim.
2. Write the event order from observability to decision, fill, cash flows and valuation. Record both data timestamp and actual availability. Never grant visibility of a future payoff by default.
3. For a matching finite example, copy the example into the research project and replace all assumptions and numbers. Keep distinct contexts when information, prices, constraints or the clearing rule change. Preserve original statements and failed branches.
4. Return a compact model card, assumptions to be challenged, exact claim, definitions to formalize and which check should come next. Select only relevant workflows. Start with admissibility for a proposed strategy, stochastic for a martingale step, equilibrium for market behavior, or empirical for a data claim.

`MODEL_PARSED` checks input structure and numerical domains. Establish economic consistency separately. Continuous-time models require a separate written specification.

## Reproduce the local check

Resolve [the helper](../../scripts/finance.py) and [the synthetic input](../../examples/f0.json) relative to this SKILL.md. With `PLUGIN` set to the absolute plugin directory two levels above this skill directory, run the following from the project.

```bash
python3 "$PLUGIN/scripts/finance.py" model "$PLUGIN/examples/f0.json"
```

For research input, substitute a project-owned JSON path only if the assumptions match. Otherwise use the mathematical workflow above and state what remains uncomputed. Read the JSON status even on nonzero exit. Code 1 means an adverse finding, 2 an input error. Store evidence in the research project, never the plugin cache. Keep `proof_verdict` unset. Do not manufacture observations or approvals.
