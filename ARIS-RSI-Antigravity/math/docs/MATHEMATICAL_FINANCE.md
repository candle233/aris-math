# 数理金融研究规范 · 从信息结构到可证伪的金融结论

**ARIS-Math 第六份规范　｜　金融扩展 1.2　｜　aris-finance 0.1.0**

先确定研究者想证明什么。交易是否可行、套利是否存在、市场是否出清、策略能否赚取净超额收益，是四个需要不同证据的问题。让每个问题拥有独立目标和证据记录。

## 1　何时调用哪项能力

项目把六项研究流程打包在一个可选的 `aris-finance` 插件里。每项工作流通过一个 `SKILL.md` 说明何时调用、核对顺序和应交付的证据。共享程序做可复算的有限检查，Lean 4 独立核验限定的形式化声明。未启用插件时，原有数学研究原型仍可单独使用。

| 需要回答的问题 | Skill | 研究交付物 | 本版可执行检查 |
|---|---|---|---|
| 交易者在何时知道什么？ | `mf-model` | 模型卡、时序、假设清单和待证命题 | 三类输入格式、参数范围、版本标识和摘要 |
| 这个条件期望或换测度步骤成立吗？ | `mf-stochastic` | 逐步列出定理、前提、证据和缺口 | 有限单期模型中物理测度下的分组条件期望 |
| 这个头寸在交易时能选出来吗？ | `mf-admissibility` | 可行性、冲突状态、成本和资金约束 | 头寸与现金可观测性、仓位界、零初始财富、终值 |
| 这个价格与配置构成均衡吗？ | `mf-equilibrium` | 各主体最优反应与出清残差 | 一维有界二次效用模型的候选均衡 |
| 能否给出满足原假设的反例？ | `mf-counterexample` | 原命题、反例见证、逐条前提及失败结论 | 按可观察状态分组搜索单期套利见证 |
| 理论如何被数据推翻？ | `mf-empirical` | 可观测预测、样本外设计和可复算指标 | 信号时序、训练标签越界、固定预测期、成本后超额收益 |

**调用原则。** 一个问题可以只用一项工作流。涉及多个步骤时，先冻结模型，再按争点分别核查。不同模型下的证据不能拼成同一证明。金融扩展复用 [数学标准](MATHEMATICAL_STANDARDS.md) 的 A–E 等级，遵循 [形式化验证](LEAN4_FORMALIZATION.md) 的范围规则。

## 2　安装与试用

配套完整项目为 `ARIS-Math-Memory-Demo.zip`。解压后进入 `aris-math-memory`，保留隐藏目录。下列三种使用方式任选一种。无需先安装上游 ARIS。插件安装不会把本项目以外的金融文献、行情或交易账户接入工具。

### 只用 Python 运行

需要 Python 3.10 或以上版本。以下示例只读合成数据，无须安装大模型客户端、Lean 或 Mathlib。

```bash
P=plugins/aris-finance
python3 "$P/scripts/finance.py" model "$P/examples/f0.json"
python3 "$P/scripts/finance.py" admissibility "$P/examples/f1.json"
python3 "$P/scripts/finance.py" equilibrium "$P/examples/market.json"
python3 -m unittest -v test_finance
```

负例有意返回非零值。直接读取 JSON 的 `status` 与 `details`。退出码 0 表示未触发该项的负向条件，1 表示策略不可行、候选均衡不匹配、时间线违规或找到套利见证，2 表示输入无效。`proof_verdict` 一律为空。

### Claude Code 单次加载

```bash
claude plugin validate ./plugins/aris-finance
claude --plugin-dir ./plugins/aris-finance
```

在该会话中试用下面的指令。

> /aris-finance:mf-admissibility 比较 f0 与 f1。找出交易前无法区分的状态，核对现金预算，解释为什么相同的算术终值不代表相同的可交易收益。

### Codex CLI 本地安装

下面的命令会登记本地插件来源并安装项目插件。希望只查看数学案例时直接使用 Python 即可。请保留解压目录，作为本地来源。

```bash
codex plugin marketplace add "$PWD"
codex plugin add aris-finance@aris-math-local
codex plugin list --marketplace aris-math-local
```

在加载插件的新会话里，明确点名技能。例如“使用 mf-equilibrium 对照 market 和 market-wrong，逐个主体算出最优持仓，再核对市场出清”。

项目根目录下的 `.agents/plugins/marketplace.json` 和 `.claude-plugin/marketplace.json` 指向同一份 `plugins/aris-finance/`。插件包含两种客户端的清单与共享的 `skills/`、`scripts/` 和 `examples/`。只安装插件时可用六项工作流及随附程序。`finance_packet.py`、原型记忆索引和 Lean 的重放命令在完整项目根目录。

## 3　模型与证据的保存

### 项目记录

每个目标至少记录 `context`、`goal`、数学表述、模型假设、允许的观测、成本单位、采用的测度、数据版本和研究阶段。命题编号形如 `Q0@1`。变更信息集、执行约定、成本口径或市场规则时分配新上下文并保留前版。保留证据产生时的原始 JSON 与执行报告。

脚本检查版本字段的形式，生成 `input_sha256` 和 `script_sha256`。前者针对规范化的完整输入，后者针对检查程序的字节。用两者连同操作名定位计算结果。摘要用于发现版本差异，不能认证报告来源。不同的测试即使共享输入，也不能拿一个操作的结论替代另一个操作。

- **模型卡**保存在项目工作区。插件的 `examples/` 只放合成基准。
- **证明与反例**分别记录争议结论、前提清单及其版本。失败搜索只登记搜索空间、失败原因和重试条件。
- **证据引用**保留实际命令、输入摘要、工具版本、范围和未决点。Agent 默认读取摘要，复核者按需展开原件。
- **长期记忆**沿用原型的只读查询。新模型不会自动加入账本。正式采用和自动撤回仍按 [实施计划](IMPLEMENTATION_PLAN.md) 分阶段开发。

### 输入约定

使用项目内复制的 JSON。精确数值可用整数或字符串，如 `"1/2"`、`"0.0003"`。不接受浮点 JSON 数字、重复字段、额外字段或同一份输入中的重复行 ID。脚本按有限范围拒绝未知模型。每个文件上限 4,000,000 字节，每张表最多 10,000 行。它适合小规模核验，大型行情先在受控程序里计算对照样本。

| 模型 | 关键字段 | 适用边界 |
|---|---|---|
| `one-period-v1` | `price, limit, entry_fee, states`。每状态含 `id, observation, p, terminal, holding, cash` | 单资产、零利率、允许借贷和卖空。每单位只收一次建仓费用。所有状态有正概率 |
| `quadratic-market-v1` | `price, supply, agents`。每个主体含 `id, value, penalty, lower, upper, position` | 价格接受者、外生供给、正二次惩罚、区间约束 |
| `event-study-v1` | `cutoff, horizon_seconds, rows`。每行含 `id, split, available, signal, fill, end, gross, benchmark, cost` | 合成时序与收益算术检查，时间为显式 UTC，收益与成本同单位 |

## 4　首批金融基准

### F01　信息与可容许策略

令 $S_0=1$，$S_1=1+X$，两状态 $X=\pm1$ 等概率。记持仓为 $q$，现金为 $b$，单位建仓费用为 $c$。对每个状态计算

$$
b+qS_0+c|q|=0,\qquad |q|\le L,\qquad V_1=b+qS_1.
$$

在相同观测下，所选的 $q$ 和 $b$ 都应一致。下表使用 $L=1,c=0,q=X,b=-X$。

| 样例 | 交易前观测 | $E_P[S_1\mid\mathcal F_0]$ | 可行性 | 终值解释 |
|---|---|---|---|---|
| `f0.json` | 两状态不可区分 | 1 | `INFEASIBLE` | 算术均值为 1，可执行收益留空 |
| `f1.json` | 已知状态，执行价仍为 1 | 在两状态分别为 2、0 | `FEASIBLE` | 在该强假设下，两状态收益均为 1 |

对 `f1` 搜索时，程序还可找到只在上涨状态买入、其余状态空仓的单独套利见证。逐一核对它的初始预算和所有状态的终值。该见证无法移植至 `f0`。`NO_WITNESS_FOUND` 表示所列搜索未找到见证。

### F02　出清与个体最优

主体 $i$ 在区间 $[l_i,u_i]$ 内最大化

$$
(v_i-p)q_i-\tfrac12\gamma_iq_i^2,\qquad \gamma_i>0.
$$

最优反应是把 $(v_i-p)/\gamma_i$ 截断到可行区间。计算全部最优反应后，再检查 $\sum_i q_i=\bar s$。示例价格为 10，供给为零，两位主体的价值参数为 12 和 9，惩罚系数为 2 和 1，持仓区间都为 $[-1,1]$。

- `market.json` 中的 $(1,-1)$ 同时满足个体最优与出清。
- `market-wrong.json` 中的 $(0,0)$ 也能出清，但两位主体都有严格改进空间。

对“全部投资者都使用 AI 后是否还有交易”的研究，先给出 AI 影响哪些信息、信念、成本或决策规则的机制，再分别检验异质性、均衡交易量、机构参与约束和净收益。上面的小模型只演示候选均衡核对，不含 AI 处理变量或动态交易量。不能由持仓差异推出真实成交、机构盈利或市场存续。

### F03　从理论到未来 30 秒收益

先把理论命题翻译为有方向的可观测预测，固定总体、经济基准、收益定义与可推翻预测的结果。样例从实际成交时刻起算 30 秒，采用

$$
t_{\mathrm{available}}\le t_{\mathrm{signal}}<t_{\mathrm{fill}}<t_{\mathrm{end}},\qquad
t_{\mathrm{end}}-t_{\mathrm{fill}}=30\text{ 秒}.
$$

训练标签须严格早于切分点结束，测试信号不得早于切分点。`events.json` 的一个测试观测按给定数值计算 $0.0006-0.0002-0.0003=0.0001$。`events-leak.json` 的信息在信号生成后才可用，拒绝输出净收益。两组均为合成数据。

从信号时刻起算 30 秒是另一种标签定义，应单独建模。真实检验另需核对数据修订、可成交报价、复权、停牌、幸存者偏差、样本分割与拟合隔离、标签重叠、相关性、多重检验和统计功效。当前程序只核对提供的时间字段和收益算术。

## 5　Lean 4 与长期记忆如何衔接

```bash
python3 memory.py build demo.jsonl demo.sqlite
python3 finance_packet.py demo.sqlite plugins/aris-finance/examples/f0.json
python3 finance_packet.py demo.sqlite plugins/aris-finance/examples/f1.json
```

`demo.sqlite` 是可重建的演示缓存，不要指向其他数据库。两条查询只引用已有无签名报告，预期为 `HISTORICAL_REFERENCE`。只有登记过的两个完整输入摘要才能匹配。调换报告会得到 `STALE_OR_INVALID`，改变一项观测、成本或版本会得到 `UNBOUND_INPUT`。这些状态不能自动决定数学命题的真假。

已有 Lean 工具链时，可从源码独立复验。报告路径须使用尚不存在的文件名。

```bash
python3 lean_bridge.py verify demo.sqlite f0 --out runs/f0-new.json
python3 finance_packet.py demo.sqlite plugins/aris-finance/examples/f0.json --report runs/f0-new.json
```

Lean 只检查两个有限状态下指定持仓的可观测性与仓位限制。现金预算、收益期望、套利搜索、均衡核对和时序检查由 Python 执行。新项目需要单独写形式规格、证明、版本绑定和独立语义复核。严禁把一个局部成功自动提升为原文主定理、创新性认证或 D/E 等级。

## 6　正式研究审查清单

1. **随机分析。** 明确概率空间、滤过、适应性与可预测性、积分定义、可积性、局部化、停时条件及测度变换。逐项说明每个极限与期望交换的依据。
2. **优化与控制。** 单列可行性、约束资格、存在性、唯一性、值函数正则性、验证定理的适用条件，以及 HJB 方程采用的解概念。
3. **资产定价。** 固定计价单位、利率、股息、成本和准许的策略类。物理测度下的收益预测与定价测度下的定价结论分开审查。
4. **均衡。** 区分参与者、最优反应、价格形成、市场出清、参与约束和偏离激励。存在性、唯一性、稳定性、比较静态分别审查。
5. **创新性与证伪。** 指定相邻文献的最接近定理，比较假设强弱、结论范围、常数、反例和经济机制。审稿时保留原版待证命题，独立核对关键引用。新案例或自动检查本身不能认定研究创新。

完整连续时间模型、一般随机积分、一般均衡求解、自动文献创新性判决和实盘回测没有在此版本实现。对这类问题，Skill 负责组织论证和暴露待证步骤。

## 7　插件维护

上游 [ARIS 的 Claude Code 清单](https://github.com/wanshuiyin/Auto-claude-code-research-in-sleep/blob/a8fa389fc7a5b92c9c65cb59401f3baa89ee60a0/.claude-plugin/plugin.json) 与 [Codex 清单](https://github.com/wanshuiyin/Auto-claude-code-research-in-sleep/blob/a8fa389fc7a5b92c9c65cb59401f3baa89ee60a0/.codex-plugin/plugin.json) 各有入口。本项目采用独立名称，两个客户端引用同一组金融工作流。合并到其他项目时，在已有的本地插件清单中追加相应条目，保留其他插件的配置，避免整文件覆盖。

维护者可参考 [OpenAI 插件打包文档](https://developers.openai.com/plugins/build/plugins) 与 [Claude Code 插件创建文档](https://code.claude.com/docs/en/plugins/create)。此包仅供本地项目使用，未公开发布。
