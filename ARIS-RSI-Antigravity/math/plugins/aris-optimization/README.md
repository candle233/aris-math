# ARIS Optimization

This independent local plugin provides six research workflows for optimization modeling, KKT certificates, duality, sensitivity analysis, discretization and counterexamples. Its Python reference routines use exact rational arithmetic on small separable quadratic programs and finite matrix examples. No external services, market accounts or model credentials are required by the scripts.

## 快速试用

在本插件目录下运行。Python 3.10+ 即可。前两项用相同的最优点，第二项故意使用错误乘子。

```bash
python3 scripts/optimize.py kkt examples/interior.json
python3 scripts/optimize.py duality examples/wrong-price.json
python3 scripts/optimize.py sensitivity examples/kink.json
python3 scripts/optimize.py discretization examples/lift.json
```

| 入口 | 对照输入 | 观察结果 |
|---|---|---|
| `opt-model` | `interior.json` | 可行总量区间和参考解 |
| `opt-kkt` | `nonoptimal.json` | 可行但不最优的候选点 |
| `opt-duality` | `wrong-price.json` | 原始点最优，乘子错误，间隙为 1/12 |
| `opt-sensitivity` | `interior.json` | 单参数导数为 (1/3, −1/3) |
| `opt-discretization` | `lift.json` | 提升后的误差为 1/4，右端界为 1/2 |
| `opt-counterexample` | `kink.json` | 两侧斜率不同，最优解唯一且在折点不可微 |

命令行子命令为入口名去掉 `opt-`。请使用整数或分数、小数字符串，避免二进制浮点输入。错误证书、正间隙、不可行候选、反例和未决局部分析都可以返回退出码 1，输入错误为 2。请同时检查 JSON 状态。

在完整项目根目录可以运行 `claude --plugin-dir ./plugins/aris-optimization`。完整项目另含财务约束核查、研究记忆与 Lean 4 的独立证明。单独部署本插件不依赖上述组件。
