---
name: mf-admissibility
description: "Check financial trading rules for admissibility, self-financing and nonanticipation. Use for 策略可容许性、未来信息、仓位界、现金头寸与交易成本。"
---

# 核验策略可行性

Use the researcher's language. Preserve the exact model version and all unresolved obligations.

1. Freeze the trading calendar, information available at the decision, execution convention, initial wealth, cash account rate, collateral, bounds and cost units. For each trade, verify holdings use only information allowed at that time.
2. On finite information cells, compare both stock and cash holdings across indistinguishable states. Reconcile the initial budget including fees. For multiple trades derive each self-financing recursion separately. Check lower wealth bounds or integrability if the theorem requires them.
3. Compute pathwise wealth. Separate arithmetic payoff for an infeasible proposal from admissible expected gain. Give the first conflicting states or budget residual. If observability is changed, assign a new context.
4. For the two canonical F0/F1 inputs, use the companion project's `finance_packet.py` when available. It links only the narrow Lean feasibility result to a matching input. Never attach it to an extended model or a profit claim.

Return feasibility, decisive constraint, witness states and limits of coverage. `INFEASIBLE` rejects this strategy only.

## Reproduce the local check

Resolve [the helper](../../scripts/finance.py) and [the synthetic input](../../examples/f0.json) relative to this SKILL.md. With `PLUGIN` set to the absolute plugin directory two levels above this skill directory, run the following from the project.

```bash
python3 "$PLUGIN/scripts/finance.py" admissibility "$PLUGIN/examples/f0.json"
```

For research input, substitute a project-owned JSON path only if the assumptions match. Otherwise use the mathematical workflow above and state what remains uncomputed. Read the JSON status even on nonzero exit. Code 1 means an adverse finding, 2 an input error. Store evidence in the research project, never the plugin cache. Keep `proof_verdict` unset. Do not manufacture observations or approvals.
