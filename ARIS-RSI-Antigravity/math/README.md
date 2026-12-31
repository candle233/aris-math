# ARIS 数学研究原型 · 优化理论与数理金融

本包将 Lean 4 形式化验证接到原有的研究记忆查询。包含 7 份开发规范、8 个可重放的形式化案例、6 份故意出错的证明、逻辑翻译器和实际运行记录。此包可独立使用，未更改上游仓库。

## 从优化理论开始

完整使用方法见 [优化理论规范](docs/OPTIMIZATION_THEORY.md)。两个插件各含 6 项工作流，按需调用。在本目录运行以下命令，无须先安装客户端。联合入口使用两个插件的随包计算程序。

```bash
python3 plugins/aris-optimization/scripts/optimize.py kkt plugins/aris-optimization/examples/interior.json
python3 joint_research.py portfolio examples/portfolio.json --gamma 2
python3 -m unittest -v test_optimization
```

| 任务 | 重放入口或示例记录 |
|---|---|
| 核对可行性、间隙、灵敏度与离散误差 | [优化案例](reports/optimization-examples.json) |
| 单期组合的收益与资金复核 | [合成输入](examples/portfolio.json) · [计算结果](reports/portfolio.json) |
| 查找出清却非最优的错误配置 | [两种独立核算结果](reports/market-recheck.json) |
| 复验两条新引理 | [给定 KKT 证书的充分性](lean/kkt/Spec.lean) · [提升后算子误差界](lean/lifted/Spec.lean) |
| 客户端本地测试 | [两个插件的校验记录](reports/combined-plugins.json) |

未准备 Lean 依赖时，普通测试可能跳过需要从源码复验的组。完整测试须使用 `ARIS_REQUIRE_FULL=1`。记忆查询只提供独立引理的历史引用。不要将示例报告解读为程序本身的形式化证明。

## 先试用数理金融插件

完整操作见 [数理金融研究规范](docs/MATHEMATICAL_FINANCE.md)。在本目录使用 Python 3.10+ 即可运行合成案例。保留压缩包中的隐藏目录，以便客户端发现插件。

```bash
python3 -m unittest -v test_finance
python3 plugins/aris-finance/scripts/finance.py equilibrium plugins/aris-finance/examples/market.json
```

在 Claude Code 中试用可运行 `claude --plugin-dir ./plugins/aris-finance`。使用 Codex CLI 时，按第六份规范的本地插件来源说明安装。插件和其六项工作流都在 `plugins/aris-finance`。只需验证示例时用上面的 Python 命令即可。

| 最想看什么 | 从这里开始 |
|---|---|
| 交易前能知道什么，是否存在未来信息 | [不可行的交易提案](plugins/aris-finance/examples/f0.json) 和 [信息改变后的对照](plugins/aris-finance/examples/f1.json) |
| 市场出清是否充分 | [不满足个体最优的配置](plugins/aris-finance/examples/market-wrong.json) |
| 未来 30 秒净收益能否计算 | [存在时序错误的样本](plugins/aris-finance/examples/events-leak.json) |
| 脚本输出与覆盖范围 | [金融案例结果](reports/finance-examples.json) · [客户端检查](reports/finance-plugin.json) |

## 先查看结果

在本目录用 Python 3.10+ 和具备 FTS5 trigram 的 SQLite 运行。以下查询不启动 Lean。

```bash
python3 memory.py build demo.jsonl demo.sqlite
python3 memory.py packet demo.sqlite BAN@1 OP@1 --lean-report reports/operator.json
```

阅读 `lean.coverage` 和 `lean.relation`。未签名的 `RECORDED_KERNEL_CHECK` 表示找到匹配的历史记录。`proof_verdict` 仍为空。`demo.sqlite` 是可重建缓存，只能使用专用路径。

## 重跑机器检查

先根据 [Lean 4 形式化验证](docs/LEAN4_FORMALIZATION.md) 第 3 节准备固定版本的依赖。仅核验 `f0`、`f1` 和 `xor` 时只需 Lean 4.19.0。其余三个案例还用到 Mathlib v4.19.0。只在可信环境运行可信的 Lean 文件。

```bash
python3 lean_bridge.py verify demo.sqlite f0
python3 lean_bridge.py verify demo.sqlite operator
ARIS_REQUIRE_FULL=1 python3 -m unittest -v
```

| 从哪里开始 | 用途 |
|---|---|
| [实施计划](docs/IMPLEMENTATION_PLAN.md) | 交给开发 Agent 的任务与验收条件 |
| [研究目标](docs/RESEARCH_VISION.md) · [数学标准](docs/MATHEMATICAL_STANDARDS.md) · [系统架构](docs/ARCHITECTURE.md) | 研究边界、D/E 条件与接口 |
| [记忆与图](ARIS-Math-Memory.md) | 检索、证明路线、证据冲突和失效查询 |
| `lean/` | 每个案例的规格、证明和版本绑定。独立审计程序为 `Audit.lean` |
| `reports/` | 机器检查记录、拒绝记录、候选路线、符号查询和测试日志 |
| [实际测试输出](reports/tests.txt) | 完整测试结果。各组断言涵盖多个子案例 |

`t1` 是反例见证，`t2` 是新的标量特例，`operator` 对应固定空间的算子扰动界。请勿混用。`f0` 与 `f1` 对照交易前信息。`xor` 说明逻辑等价式的证明不会消解外部证据冲突。

开发新案例时，复制一份规格和证明，按形式化规范第 6 节运行 `init` 绑定自己的目标。避免自动批准未做语义复核的形式化结果。
