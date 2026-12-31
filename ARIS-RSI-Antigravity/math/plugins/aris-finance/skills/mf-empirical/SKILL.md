---
name: mf-empirical
description: "Translate a mathematical finance mechanism into a testable empirical design. Use for 样本外验证、30 秒预测、事件时间、成本后超额收益、校准与理论证伪。"
---

# 衔接理论与实证

Use the researcher's language. Preserve the exact model version and all unresolved obligations.

1. Specify the mathematical implication, measurable proxy, population, horizon, benchmark, directional prediction and falsification criterion before inspecting outcomes. Separate analytic, simulated, calibrated and real out-of-sample evidence.
2. Freeze universe membership, publication lags, revisions, signal availability, fill latency and label definition. Use a chronological split with train labels ending before the cutoff. Define embargo, overlap treatment, fees, spreads and impact. Explicitly record whether the horizon starts at execution or decision.
3. For the synthetic event fixture, check availability ≤ signal < fill < label end and a fixed horizon from fill. If a row fails, report the failure and withhold the estimate. The helper takes supplied gross, benchmark and cost returns in the same units.
4. For market data, separately verify source lineage, survivorship, bid/ask executability, split-local feature fitting, cross-sectional dependence, multiple testing and robust inference. Do not claim significance from the illustrative arithmetic mean.

Return the testable prediction, event and sample definitions, exclusion reasons, benchmark-adjusted net effect if permitted and unresolved identification risks. Empirical evidence does not prove a mathematical implication.

## Reproduce the local check

Resolve [the helper](../../scripts/finance.py) and [the synthetic input](../../examples/events.json) relative to this SKILL.md. With `PLUGIN` set to the absolute plugin directory two levels above this skill directory, run the following from the project.

```bash
python3 "$PLUGIN/scripts/finance.py" empirical "$PLUGIN/examples/events.json"
```

For research input, substitute a project-owned JSON path only if the assumptions match. Otherwise use the mathematical workflow above and state what remains uncomputed. Read the JSON status even on nonzero exit. Code 1 means an adverse finding, 2 an input error. Store evidence in the research project, never the plugin cache. Keep `proof_verdict` unset. Do not manufacture observations or approvals.
