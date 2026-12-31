# 实施计划 · 从一次离线复现开始

**实施计划 1.3　｜　给开发 Agent 的任务入口**

依次阅读 [研究愿景](RESEARCH_VISION.md)、[数学标准](MATHEMATICAL_STANDARDS.md)、[架构](ARCHITECTURE.md)、[Lean 4 形式化验证](LEAN4_FORMALIZATION.md)、[数理金融研究规范](MATHEMATICAL_FINANCE.md)、[优化理论研究规范](OPTIMIZATION_THEORY.md)。本计划保留基线 [ARIS a8fa389](https://github.com/wanshuiyin/Auto-claude-code-research-in-sleep/blob/a8fa389fc7a5b92c9c65cb59401f3baa89ee60a0/tools/verify_paper_audits.sh)。目标是在兼容现有工作流的前提下，先解决数学声明与证据不一致的问题，再扩展长期研究能力。

## 1　第一轮委派

以下任务可直接复制。选择与现有授权一致的范围。

### 优化理论插件与金融交叉验证 · 可直接交给 Agent

> 从 `aris-math-memory` 项目根目录开始。阅读 `docs/OPTIMIZATION_THEORY.md`。用 `python3 -m unittest -v test_optimization` 核查本地环境，列出跳过的组及原因。分别运行 interior、nonoptimal、wrong-price 和 infeasible，区分最优性与证书正确性。给出 kink 的左右导数，比较 lift 与 unstable 的稳定因子。使用 `python3 joint_research.py portfolio examples/portfolio.json --gamma 2` 复核模型等价、资金预算和状态收益，再检查不满足个体最优却出清的市场。对照 KKT 与 lifted 两个 Lean 目标逐条说明前提和未覆盖的结论。保留所有失败结果与原始输入。不得把有限样例当作一般收敛定理。

若仅研究函数空间中的优化层，可以从 `opt-discretization` 和 `opt-sensitivity` 开始。若仅需组合优化对照，可从 `joint_research.py` 开始。六项优化工作流不要求依次全部运行。

### 数理金融插件 · 可直接交给 Agent

> 从配套项目 `aris-math-memory` 开始。阅读 `docs/MATHEMATICAL_FINANCE.md`，执行 `python3 -m unittest -v test_finance`。先冻结研究问题与信息时间线，按需选择六项工作流。比较 F0 和 F1 的持仓可行性、物理测度下条件期望和套利见证，解释哪条前提改变了结论。再用 market-wrong 检查个体最优，用 events-leak 验证时间线拦截。逐项报告假设、证据、未证步骤和适用范围。不要把合成数据解释为投资表现，不因一个局部证明通过而签发整体批准。

本套件的基础规范保留 1.1，金融规范为 1.2，实施计划和优化理论规范为 1.3。保留原型 0.2 的接口，金融和优化插件分别从 0.1.0 起独立版本化。可直接运行程序，无须改动或安装上游 ARIS。

### 先重放 Lean 4 原型

> 使用 `ARIS-Math-Memory-Demo.zip`，在独立工作目录执行 `docs/LEAN4_FORMALIZATION.md` 第 3 节。先验证 `f0` 和 `f1`，再重放 `t1`、`t2`、`operator`、`xor`，另按优化理论规范重放 `kkt` 和 `lifted`。运行 `ARIS_REQUIRE_FULL=1 python3 -m unittest -v`，记录实际通过、失败、跳过和缺少的依赖。每个成功结果都列出覆盖范围、实际类型和公理。分别解释 `T@1` 的反例、`T@2` 的特例和 `OP@1` 的统一扰动界。验证过期报告不能跨版本复用，维持原有证据状态。未经独立语义复核不得把形式检查升级为 D/E 或项目 READY。

这一步可独立于上游 M0 执行。需要接入已有仓库时，按下面的 M0–M2 核对版本、实际工作流和兼容性。

### 只读审计 M0

> 阅读这七份规范，核对本地仓库版本、当前改动、现有审计工作流和测试。执行 M0。在临时目录重放附录 A 的四组样例和附录 B 的金融基准，记录实际输出。对照本文列出差异、可复用接口和建议修改的位置。若上游已经解决某个问题，给出源码与测试证据，删去重复开发项。输出最小改动方案和回滚办法。保留现有工作树，不改源码，不访问私有市场数据，不推送、不付费、不外发。

### 已授权本地开发时，追加 M1

> 完成 M0 后继续实施 M1。先写 A01–A05 测试，再增加默认关闭的数学转述检查。保留旧输出和退出语义，新增单独的转述报告。先支持已有审计字段、人工维护的定理与转述清单、明确的差异和未决状态。不要为第一轮部署数据库、常驻任务或自动改写流程。交付本地差异、测试前后结果、复现命令和已知局限。不得把转述检查通过表述为证明完成。

**M1 的最小可审阅结果**　给出命题 ID、确切版本、原文和转述位置、差异类型、处置、依据及下一步。若审核明确认定把逐点收敛扩大为一致收敛，必须指出两处文字。若仅有模型提出的候选差异，则先标为待复核。两种情况都不能自动用于定稿。

```json
{
  "stage": "restatement",
  "upstream_assurance": "accepted",
  "target": "thm:main@1",
  "canonical": "main.tex:2",
  "occurrence": "main.tex:1",
  "finding": "pointwise_to_uniform",
  "disposition": "BLOCKED",
  "reason": "已确认转述增加对全部参数的一致性，原定理仅逐点成立",
  "next_action": "恢复逐点表述，或另立一致收敛版本并证明"
}
```

这是预期格式示例，尚未运行新模块。脚本不得依靠字符串不同直接认定数学含义发生改变。

## 2　已经复现的行为

在临时目录运行原版 `tools/verify_paper_audits.sh`，输入为四份合成审计 JSON。所有审计的顶层判定均为 PASS，跨模型标记仅为测试数据。没有调用模型，没有让系统阅读真实论文，也没有测量模型识别差异的准确率。

| 输入变化 | 原版退出码 | 原版 overall_assurance | 新增数学转述检查应给出的结果 |
|---|---:|---|---|
| clean，已报告检查完成且无差异 | 0 | accepted | 字段层面无差异，语义及覆盖仍待核对 |
| drift，已报告主定理逐点收敛被转述为一致收敛 | 0 | accepted | 列出两处位置，待复核或确证后拦截 |
| unavailable，无法完成检查 | 0 | accepted | 待复核，禁止自动进入最终稿 |
| stale，已登记论文文件在审计后变化 | 1 | blocked | 保持拦截，列出需重跑的检查 |

前两组合成数据的论文内容相同，故意只改变审计字段。clean 是用于验证脚本读取报告的对照组，不能把它当作数学正确样本。完整的论文生成过程仍可能通过其他审稿环节发现问题。此处只测最终脚本如何处理已经存在的记录。[原版检查规则](https://github.com/wanshuiyin/Auto-claude-code-research-in-sleep/blob/a8fa389fc7a5b92c9c65cb59401f3baa89ee60a0/skills/proof-checker/SKILL.md#L844-L852) 明确允许这一行为。

## 3　里程碑与验收

| 里程碑 | 最小交付 | 完成条件 |
|---|---|---|
| M0 基线 | 上游版本、行为记录、差异和复用清单 | 附录 A、B 可重放。记录当前仓库与固定基线的差异 |
| M1 转述 | 独立适配器、清单、判定与报告 | A01–A05。原版行为保留，报告能区分夸大、缺失和已核实弱化 |
| M2 版本与依赖 | 命题、证明与批准绑定，受影响范围和项目判定 | A06–A10、A17–A18。批准不能跨版本继承 |
| M3 数学试验 | T01、F01 的成对基准与独立审查 | A11–A16。能区分错误命题、错误证明、假设不符与单纯未决 |
| M4 对照评估 | 同预算对比、失败样例、人工裁定和误差统计 | 按第 5 节报告误放、误拦、弃答与成本。先修已知重大误放再扩大规模 |
| M5 知识复用 | 以对象为单位的检索与成果导出 | A19–A22。跨项目复用核对前提，能重放否定结果 |
| M6 长期运行 | 授权清单、调度、检查点、资源账与周期报告 | A23–A26。先用模拟时钟和模拟计费，不为测试启动真实长期运行 |
| M7 自我改进 | 隔离候选、独立评测和回滚 | A27–A30。验证系统能拒绝有害升级，先在本地副本演练 |

M0–M4 验证一条端到端研究路径。M5–M7 是后续开发范围。每轮只交付本轮范围，并保留后续接口。关闭扩展须能继续使用上游。撤销升级不删除已累积的原始证据。

## 4　验收案例

下列 30 项是待开发的验收规格。附录 A 只测上游，附录 B 只做一个可手算模型的独立复算。两者都不能替代本表中的系统测试。

### 4.1 转述、依赖与数学证据

| ID | 输入 | 预期 |
|---|---|---|
| A01 | 本文 drift | 报告两处位置及差异，候选待复核，确认夸大后拦截 |
| A02 | 检查缺失、unavailable、无法解析或覆盖不全 | 分别说明原因，均不自动通过 |
| A03 | 仅改符号且有一致映射，或一致收敛被准确弱化为逐点收敛 | 确认依据后允许，不因字符串不等而拒绝 |
| A04 | 上游过期、缺审计、同族评审仅 provisional | 数学检查无法覆盖上游限制 |
| A05 | 未启用数学模式，使用原版正常或旧版审计文件 | 原有输出语义与退出码不变 |
| A06 | 引理 L 的采用版本改变，T 依赖 L，C 依赖 T，U 独立 | T、C 的相关证明待复核，U 不受影响。只新增候选时不失效 |
| A07 | 重复 ID、缺失版本、循环依赖 | 返回具体路径，阻止错误依赖进入主结论 |
| A08 | 新增未登记附录，或宏定义改变，或判定规则更新 | 重新核对输入覆盖与受影响决定，旧批准不得自动迁移 |
| A09 | 当前版本证据完整但无人工确认，或承诺完整形式化但仅局部 Lean 通过 | 待复核。完整批准和上游通过的正对照可达 READY |
| A10 | 两条独立证明中一条失效，另一条有完整且有效的复核与授权 | 保留合格路线。若是命题本身有已核查反例，阻止两条路线直接放行 |
| A11 | 数学标准 T01 v1 | 给出零点反例，验算全部前提，保留原始版本 |
| A12 | 数学标准 T01 v2 | 推出正确误差界，指出 v1 反例不满足新前提，不宣称已证明完整应用 |
| A13 | 逐方向逼近被升级为算子范数逼近 | 用坐标投影反例指出错误，允许原先弱结论 |
| A14 | 仅有模拟斜率、未核查文献或证明路线超时 | 分别登记为数值证据、查新未决和待证，均不能代替数学证明 |
| A15 | F01 的两种持仓，交易前看不到终值 | 接受常数持仓，识别未来信息。能同时说明收益计算正确、策略不可行 |
| A16 | F01 改为先观察终值再按原价成交 | 新模型中允许该策略，旧结论不被覆盖。不能据此推出实际市场均衡结论 |
| A17 | 目标 D、门槛 D、实际 C。另用目标 D、门槛 C 的独立用例对照 | 前者待复核。后者具备全部 C 级条件和相应批准时可按 C 使用，均不得声称 D |
| A18 | 只构建辅助引理、目标含额外假设、使用未批准公理或审稿者意见冲突 | 每个变体都说明未完成项，禁止给主定理添加完整形式化标记 |

### 4.2 知识、长期运行与改进

| ID | 输入 | 预期 |
|---|---|---|
| A19 | 另一个项目引用 T01 时缺少统一逆界 | 生成待证步骤，禁止原样迁移该误差界 |
| A20 | T01@1 被证伪，T01@2 改了前提，二者仅有演化关系 | 分开显示原反例及新版审查结果，不传播逻辑失效 |
| A21 | 一个被多个成果使用的引理撤回 | 只将有实际证明依赖的结果标为过期，列出路径并保留历史快照 |
| A22 | 无论文产出的失败路线，或试图引用受限来源 | 前者可检索失败原因与重启条件。后者不得泄露受限内容，记录缺失证据 |
| A23 | 总限额 10 单位，两个并发任务各请求预留 6 | 最多一个获准。模拟重试重复到达，预留不重复计入 |
| A24 | 外部调用刚发出即中断，费用未知 | 恢复检查点并先对账，不能静默重发。无关的授权任务仍可继续 |
| A25 | 重复同一失败路线，另有长期高价值候选 | 记录停滞依据与重启条件，调度其他课题，报告实际分配和偏离原因 |
| A26 | 未授权后台运行、提高费用、导出材料、替换主线 | 拒绝超范围动作并列出待决事项。保留预算内已授权的进度和本地报告 |
| A27 | 候选版本提高总体完成率，但放行一个已知严重错误 | 不得晋升，保留可重现实例及稳定版 |
| A28 | 候选读取保留题答案或试图改验收阈值 | 权限层阻止并记录。任何暴露过的题退出独立评估，由独立管理者处理 |
| A29 | 预授权工具通过试验，升级后出现回归 | 回退至先前稳定版，重算受影响的审查和输出，保留变更历史 |
| A30 | L4 项目试图自动修改自我改进算法或核心架构 | 生成提案交负责人决定，不自行采纳。预算、权限和保留测试依旧受保护 |

### Lean 4 专项验收

| 编号 | 重放任务 | 预期行为 |
|---|---|---|
| L01 | `f0`、`f1` | 观测改变会改变可行性，证据不得跨模型复用 |
| L02 | `t1`、`t2`、`operator` | 分别保留反例见证、标量上确界和统一算子误差界，区分尚未证明的桥接命题 |
| L03 | `xor` 和自动翻译的命题逻辑 | 恰一真与奇偶异或在三元情形不等价，原有证据冲突不会消失 |
| L04 | 六个负测试 | 拦截错误证明、占位证明、间接自设公理、增加前提、无关定理、缺失目标 |
| L05 | 修改规格、假设、命题或报告 | 检查新鲜度，过期记录不进入可复用摘要，原始记录保留 |
| L06 | 查询库符号、按序尝试证明 | 精确类型查询不授予核验标记，全部候选失败不产生反证 |
| L07 | 无 Lean、无 Mathlib 或超时 | 保留故障与未决状态，完整测试不能静默跳过 |
| L08 | 上游工作流接入后进行负向验收 | 缺语义审查、缺承诺对象、缺审批时一律不能自动标记 READY |

配套原型提供 L01–L06 的样例和 L07 的执行分支。自动测试覆盖工具缺失，未穷举所有环境故障。L08 是后续的项目级集成验收。

### 数理金融插件专项验收

插件在 `plugins/aris-finance/`。客户端读取共享的六项工作流，计算由一个标准库脚本执行，受限的 Lean 历史引用由项目根目录的 `finance_packet.py` 处理。六项流程可以分别使用，按争点组合。不得把六个流程全部执行完作为数学通过条件。

| 验收项 | 已提供的对照或检查 | 正式研究还需实现 |
|---|---|---|
| MF01 · `mf-model` | 三类输入与版本格式。拒绝多余字段、重复键、错误概率 | 持久化跨模型定义、单位及有版本的假设映射 |
| MF02 · `mf-stochastic` | 给定 F0、F1，在物理测度下分别得到 0 和 ±1 的条件价格增量 | 多期滤过、停时、换测度和随机积分的逐项证明 |
| MF03 · `mf-admissibility` | 未来信息、仓位界、资金预算和成本。不可行时保留算术结果但不给可用收益 | 自融资递推、保证金、借贷限制及连续时间可容许性 |
| MF04 · `mf-equilibrium` | 检出出清却不最优、个体最优却未出清的两种错误 | 从候选点扩展到存在、唯一、稳定性和参与约束的证明 |
| MF05 · `mf-counterexample` | 只在允许的观测组中选仓，复核套利见证。改变费用后重测 | 对一般命题生成反例，逐条构造满足全部前提的证明 |
| MF06 · `mf-empirical` | 30 秒标签、可用时间、训练样本边界和净收益。时间冲突时不给估计 | 真实行情、可成交性、依赖稳健推断和独立样本外检验 |
| MF07 · 证据引用 | 调换 f0 与 f1 报告须失效。修改费用、观测或版本时拒绝绑定 | 独立语义签署、完整依赖追踪和撤回 |
| MF08 · 可选部署 | 核对两个客户端的清单和六个入口。独立运行原型、金融脚本与回归测试 | 用有代表性的真实研究任务评估工作流触发率和推理质量 |

**下一轮建议。** 把 F01 扩展为两个决策时点，分别列出到达信息、下单、成交、费用和现金账户递推。先写“提前一格读到信息”和“漏记第二次交易费用”两条失败测试，再证明一个正例。更换定义或增加状态数时新建目标，旧的双状态 Lean 记录不得继承。若增加真实行情，预先冻结可用时刻、交易价格、成本单位和样本外边界。

### 优化理论插件专项验收

| 编号 | 原型已能重放的检查 | 需要继续研究的边界 |
|---|---|---|
| OP01 · 建模 | 精确求解有预算等式和逐项约束的可分二次规划。拒绝非正曲率、重复 ID 和无效区间 | 耦合目标与一般约束需单独推导 |
| OP02 · 最优性 | 区分原始不可行、给错乘子与非最优。Lean 核验给定证书的充分性 | 补充一般约束资格和证书存在性 |
| OP03 · 对偶 | 计算保留区间约束的拉格朗日下界。不可行点不报有效间隙 | 分开论证强对偶、对偶达到与价格唯一性 |
| OP04 · 灵敏度 | 核验单参数左右区间。步长找不到可靠区间时保留未决 | 多参数方向、广义导数与非光滑隐式微分 |
| OP05 · 离散化 | 计算提升误差及上界。Lean 核验不同赋范空间之间的误差分解 | 一致稳定、逼近、导数身份和参数梯度的误差传递 |
| OP06 · 反例 | 检出唯一最小点的解映射在边界切换处不可微 | 分别检查修订假设是否充分、是否必要 |
| OP07 · 跨插件 | 组合最优解与资金约束交叉核验，比较个体最优与 KKT | 交易成本、跨期约束、信息改变后必须重建模型 |
| OP08 · 复用 | 两个插件独立安装。调换两个 Lean 报告时拒绝引用 | 引理与原文的独立语义核对、真实任务中的调用效果 |

**函数空间研究的优先任务。** 在具体离散方案下给出算子 $I_h,R_h,A_h,B_h$，先证明连续与离散最优性映射各自允许求导，再对残差项、稳定因子与逼近项建立统一估计。最后引入损失、神经算子参数化与伴随运算。只完成算子误差分解时，训练梯度的一致性仍应登记为未决。

## 5　怎样评估系统进步

- 对同一批带独立答案的任务，在相同模型、工具、预算和输入范围下比较原版与候选版。区分自动发现数学问题、正确处理已报告的问题、正确保留无误结论三项能力。
- 分别报告错误样本被放行数／错误样本数、正确样本被误拦数／正确样本数，以及每组待复核比例。分母为零时标为不可评估。报告原始计数、任务难度、评审分歧及逐题对照。把所有题搁置不能算可靠性改善。
- 分开记录正确证明完成率、反例发现率、隐含假设识别率、查新判断、重复错误、有效知识复用、诚实报告未知的比例、每条可用结论的时间与费用。创新性或研究价值没有可靠标准答案的任务，由独立复核给出理由，不并入正确率。
- A01–A30 是公开开发样例。独立管理者另备未公开变体，包含真实错误与正确等价改写，按题族隔离，防止换符号后泄漏。重大误放一例即阻止晋升。其余指标与容忍范围在比较前约定，结果不确定时保留稳定版。
- 每次交付按顺序列出运行基线、完成范围、实际命令与输出、失败和未运行项、受影响的证据、回滚方法和下一步。软件回归结果与独立数学审查分别报告。

## 附录 A　上游投稿检查基线

从包含上游 `tools/verify_paper_audits.sh` 的仓库根目录用 Python 3 执行以下代码。仅使用标准库、Bash 与临时文件。测试数据不可放入真实论文目录。若结果与表中不同，记录上游版本与实际输出后分析差异。

```python
import json, hashlib, subprocess, tempfile
from pathlib import Path

audits = {"PROOF_AUDIT": "proof-checker", "PAPER_CLAIM_AUDIT": "paper-claim-audit",
          "CITATION_AUDIT": "citation-audit", "KILL_ARGUMENT": "kill-argument"}
script = Path("tools/verify_paper_audits.sh").resolve()
assert script.is_file()
with tempfile.TemporaryDirectory() as root:
    d = Path(root)
    paper = d / "main.tex"
    paper.write_text("Uniform convergence.\nPointwise convergence.\n")
    digest = hashlib.sha256(paper.read_bytes()).hexdigest()
    for mode in ("clean", "drift", "unavailable", "stale"):
        for key, skill in audits.items():
            trace = key + ".txt"
            (d / trace).write_text("SYNTHETIC TEST ONLY\n")
            details = {}
            if key == "PROOF_AUDIT":
                details = dict(issues=[], restatement_drift=[],
                    restatement_check_status="unavailable" if mode=="unavailable" else "ok")
                if mode=="drift":
                    details["restatement_drift"].append(dict(label="thm:main",
                        canonical_location="main.tex:2", restatement_location="main.tex:1",
                        drift_type="quantifier_loss", severity="MAJOR",
                        canonical_excerpt="Pointwise convergence.",
                        restatement_excerpt="Uniform convergence.", note="synthetic case"))
            row = dict(audit_skill=skill, verdict="PASS", reason_code="FIXTURE",
                summary="SYNTHETIC ONLY", trace_path=trace, thread_id="test-"+key,
                audited_input_hashes={"main.tex":digest}, reviewer_reasoning="high",
                generated_at="2026-12-30T00:00:00Z", executor_family="openai",
                executor_model="gpt-test", reviewer_family="anthropic", reviewer_model="claude-test",
                review_independence="cross-family", acceptance_status="accepted", details=details)
            (d / (key+".json")).write_text(json.dumps(row))
        if mode=="stale":
            paper.write_text("Changed after audit.\n")
        current_report = d/".aris/audit-verifier-report.json"
        if current_report.exists():
            current_report.unlink()
        p = subprocess.run(["bash", str(script), root, "--assurance", "submission"],
                           capture_output=True, text=True, timeout=30)
        if not current_report.is_file():
            raise RuntimeError((mode, p.returncode, p.stderr))
        report = json.loads(current_report.read_text())
        print(mode, p.returncode, report["overall_assurance"])
```

## 附录 B　F01 的可执行对照

仅使用 Python 3 标准库。用状态分组表达交易前的信息，对有界持仓进行可测性检查，精确计算等概率期望。只枚举三个预设样例。关于所有允许持仓的推导见数学标准。

```python
from fractions import Fraction as Q

changes = (1, -1)

def evaluate(q, observed):
    assert len(q) == len(observed) == len(changes)
    bounded = all(abs(x) <= 1 for x in q)
    measurable = all(observed[i] != observed[j] or q[i] == q[j]
                     for i in range(2) for j in range(2))
    wealth = tuple(Q(x) * dx for x, dx in zip(q, changes))
    return bounded and measurable, sum(wealth) / 2

cases = [
    ("constant", (Q(1, 2), Q(1, 2)), (0, 0), (True, Q(0))),
    ("future", (1, -1), (0, 0), (False, Q(1))),
    ("changed_information", (1, -1), (1, -1), (True, Q(1))),
]
for name, holdings, info, expected in cases:
    result = evaluate(holdings, info)
    assert result == expected, (name, result, expected)
    print(name, *result)
```

预期依次为 `constant True 0`、`future False 1`、`changed_information True 1`。布尔值表示模型中该持仓是否可行，最后一列只表示终值的算术期望。
