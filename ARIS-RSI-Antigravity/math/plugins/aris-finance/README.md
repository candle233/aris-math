# ARIS Finance

This independent research plugin provides six workflows for modeling financial markets, auditing stochastic arguments, verifying admissibility, checking proposed equilibria, constructing counterexamples and designing out-of-sample tests. It includes synthetic one-period, quadratic-market and event-time examples. It does not trade, send data to services or issue a final proof verdict. Scripts require Python 3.10 or later and the standard library.

## 在本地试用

从插件目录执行下列两条命令。第一条预期返回 `INFEASIBLE` 和退出码 1，第二条返回 `FEASIBLE` 和退出码 0。

```bash
python3 scripts/finance.py admissibility examples/f0.json
python3 scripts/finance.py admissibility examples/f1.json
```

从项目根目录可用 `claude --plugin-dir ./plugins/aris-finance` 加载本插件。示例调用为 `/aris-finance:mf-admissibility 比较 F0 与 F1 的可行性，给出信息约束和未覆盖的部分。`

| 工作流 | 脚本子命令 | 可替换的合成输入 |
|---|---|---|
| `mf-model` | `model` | 全部 |
| `mf-stochastic` | `stochastic` | `f0.json`、`f1.json` |
| `mf-admissibility` | `admissibility` | `f0.json`、`f1.json` |
| `mf-equilibrium` | `equilibrium` | `market.json`、`market-wrong.json` |
| `mf-counterexample` | `counterexample` | `f0.json`、`f1.json` |
| `mf-empirical` | `empirical` | `events.json`、`events-leak.json` |

文件存放在 `examples/` 中。把输入复制到项目中另存版本，避免改写插件里的基准案例。数值采用整数、分数字符串或小数字符串。布尔值和浮点 JSON 数字会被拒绝。退出码 0 表示该项检查完成且未触发预设的负向标记，1 表示发现约束违反或找到套利见证，2 表示输入错误。以 JSON 的 `status` 和范围说明判读。

完整的研究规范、独立重放入口和两个受限 Lean 引用在配套 ARIS-Math 项目中。只安装此插件也可运行上表中的检查。
