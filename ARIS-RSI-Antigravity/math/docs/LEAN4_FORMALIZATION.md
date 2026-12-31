# Lean 4 形式化验证 · 从研究命题到可回放的证明

**ARIS 数学研究扩展 1.1　｜　配套原型 0.2**

研究者首先要确认 Lean 检查的命题与自己想证明的命题一致。这个模块把形式化目标、候选证明和独立检查分开。每次验证都返回具体的命题版本、覆盖范围、编译结果和传递公理。机器成功只登记为 `KERNEL_CHECKED`。原研究命题仍需语义复核、数学审查与采用决定。

适用配套包为 `ARIS-Math-Memory-Demo.zip`。下列命令均在解压后的 `aris-math-memory` 中运行。本文与 [数学标准](MATHEMATICAL_STANDARDS.md)、[系统架构](ARCHITECTURE.md) 和 [实施计划](IMPLEMENTATION_PLAN.md) 配套。

## 1　先看一条研究路线

令 $J_h(u,\theta)=\frac12(u-S_h(\theta))^2$。研究者问，若目标关于 $u$ 一致强凸，解映射一致收敛到可微极限，能否交换求导和取极限？

| 研究对象 | Lean 实际检查了什么 | 仍需解决什么 |
|---|---|---|
| `OPT@1 / T@1`，案例 `t1` | 对 $S_h=h\sin(\theta/h)$，给出光滑性、强凸恒等式、唯一最优解、统一误差界、一致趋零和零点导数不趋向极限导数的证明 | 形式化的是具体反例见证。需核对它满足原猜想所有前提，未把任意目标族的全称猜想及其归约编码进该文件 |
| `OPT@1 / T@2`，案例 `t2` | 振幅改为 $h^2$，$0<h\le1$。唯一解处处可微，$\sup_{\theta\in\mathbb R}\lvert S'_h(\theta)\rvert=h$ | 只适用于指定的标量目标族。上确界等式比原问题的上界更强 |
| `BAN@1 / OP@1`，案例 `operator` | 对每个固定 $h$，在固定的实赋范空间上证明下面的统一算子扰动界 | 未证明求导公式、变空间离散化或训练梯度的一致性。需要独立证明这些桥接步骤 |

**注意编号。** [数学标准](MATHEMATICAL_STANDARDS.md) 的 T01 v2 对应 `operator`。`T@2` 是演示账本里的标量修正版。二者使用不同的定义和假设，不能共用证明。

对第三项，令 $X,Y,P$ 为固定实赋范空间，$\varnothing\ne K\subseteq P$。在每个参数点，$A_h,A:X\to Y$ 为有界线性同构，$B_h,B:P\to Y$ 为有界线性算子。定义 $D_h=-A_h^{-1}B_h,\ D=-A^{-1}B$。对全部 $\theta\in K$ 假设

$$
\|A_h^{-1}\|\le M,\quad \|D\|\le L,\quad
\|A_h-A\|\le a,\quad \|B_h-B\|\le b .
$$

程序先证明残差恒等式 $D_h-D=A_h^{-1}[(B-B_h)-(A_h-A)D]$，再由复合算子的范数界和三角不等式推出

$$
\sup_{\theta\in K}\|D_h(\theta)-D(\theta)\|\le M(b+La).
$$

这个证明没有用到完备性或有限维性。它允许固定的 Banach 空间。若要把右侧小量变成某一变空间模型的梯度收敛结论，须另立目标，明确提升算子、逼近误差、稳定常数及收敛方式。

## 2　第二组对照与逻辑

| 案例 | 对象 | 形式命题的范围 |
|---|---|---|
| `f0` | `F0@1 / Q0@1` | 两状态的交易前观测相同。持仓 $q=X$ 不满足可行性，理由是观测相同的状态给出不同持仓 |
| `f1` | `F1@1 / Q1@1` | 交易前观测揭示状态。同一个 $q=X$ 满足信息约束和仓位界 |
| `xor` | `LOG@1 / Z@1` | 证明 $(P\lor Q)\land\neg(P\land Q)$ 等价于 $(P\land\neg Q)\lor(\neg P\land Q)$。没有断言未知的 $P,Q$ 中必有一个为真 |

金融案例用 `Bool` 编码状态，`Int` 编码指定持仓，以同一信息集上取值相同刻画这个有限例子的可测性。没有编码收益期望、无套利、一般滤过或市场均衡。`f0` 的目标是可行性的否定，成功检查的证据极性为负。`xor` 的极性为空，演示账本里的 `CONFLICT` 仍须处理。

## 3　运行和复现

### 3.1　无须安装 Lean 也能先看报告

需要 Python 3.10+ 及支持 FTS5 trigram 的 SQLite。`build` 会重建指定的专用缓存文件。不要使用已有业务数据库的路径。

```bash
python3 memory.py build demo.jsonl demo.sqlite
python3 memory.py packet demo.sqlite BAN@1 OP@1 --lean-report reports/operator.json
python3 memory.py packet demo.sqlite OPT@1 T@2 --lean-report reports/t1.json
python3 -m unittest -v test_memory
```

第一条查询应有 `RECORDED_KERNEL_CHECK` 和 `unsigned=true`。第二条故意把旧反例给新目标，应有 `STALE_OR_INVALID`。历史查询不拉取依赖，也不启动 Lean。检查报告的 `steps`、`binding`、`audit.expected`、`audit.actual`、`audit.axioms` 与 `audit.spec_axioms` 可以复查具体结果。

### 3.2　重新验证核心样例

固定 [Lean 4.19.0](https://github.com/leanprover/lean4/releases/tag/v4.19.0)，发布版提交 `6caaee842e9495688c1567e78c0e68dbb96942aa`。若已有该版本并可直接使用 `lean`，可跳过第一行。使用 [elan](https://github.com/leanprover/elan) 时，先在可联网的环境准备工具链。

```bash
elan toolchain install leanprover/lean4:v4.19.0
lean --version
python3 lean_bridge.py verify demo.sqlite f0
python3 lean_bridge.py verify demo.sqlite f1
python3 lean_bridge.py verify demo.sqlite xor
python3 lean_bridge.py logic '["xor",["atom","P"],["atom","Q"]]'
python3 lean_bridge.py search demo.sqlite f0 lean/negative/changed.lean lean/f0/Proof.lean
```

`search` 按给定顺序尝试 1 至 8 份证明，共用同一目标，遇到第一份通过的证明就停止。查看 `trials` 中的失败原因和从 0 开始的 `selected`。耗尽路线只能说明本次没有通过的候选。若要给记忆查询引用新路线，先将选中版本登记为相应案例的正式候选，再单独运行 `verify` 保存新报告。

### 3.3　重放优化理论与算子样例

原型锁定 [Mathlib v4.19.0](https://github.com/leanprover-community/mathlib4/tree/c44e0c8ee63ca166450922a373c7409c5d26b00b)。**已有对应的独立 Mathlib 工作树**时，设置 `ARIS_MATHLIB` 指向该工作树的绝对路径。它应含 `lake-manifest.json`、`.lake/build/lib/lean` 与 `.lake/packages`。需要先准备下列模块的编译缓存。

**新建依赖环境**时，使用随包的 Lake 配置。首次需要 Git、可用网络和磁盘空间。下面的模块列表覆盖内置样例和它们的导入。不同网络环境下，下载和缓存可能需要单独配置。

```bash
unset ARIS_MATHLIB
(
  cd mathlib-env || exit 1
  MATHLIB_NO_CACHE_ON_UPDATE=1 lake update &&
  lake exe cache get Mathlib.Analysis.SpecialFunctions.Trigonometric.Deriv \
    Mathlib.Tactic.FieldSimp Mathlib.Tactic.Ring \
    Mathlib.Analysis.NormedSpace.OperatorNorm.Basic Mathlib.Tactic.Abel
)
```

准备好上述任一环境后执行以下命令。`--out` 只创建新报告，重复运行要换新文件名，也可省略这个参数查看标准输出。

```bash
python3 lean_bridge.py lookup demo.sqlite t2 Real.hasDerivAt_sin Real.abs_cos_le_one csSup_le
python3 lean_bridge.py verify demo.sqlite t1
python3 lean_bridge.py verify demo.sqlite t2
python3 lean_bridge.py verify demo.sqlite operator --out runs/operator-001.json
python3 memory.py packet demo.sqlite BAN@1 OP@1 --lean-report runs/operator-001.json
ARIS_REQUIRE_FULL=1 python3 -m unittest -v
```

`lookup` 对已经导入的 1 至 32 个精确标识符执行 `#check`，结果在最后一步的 `stdout`。它不扫描全部 Mathlib。完整测试模式要求工具链与 Mathlib 都可用，缺失时会失败。普通测试在未发现相应环境时可跳过相关组。分发包内有源文件与本次 JSON 记录，未打包 Lean 二进制文件、Mathlib 源码或编译缓存。

## 4　Agent 工作协议

### 确定形式化范围

研究发现负责提出命题和候选改写。证伪负责找反例、必要条件和边界情形。数学验证负责逐步复核数学论证。**形式化验证**单独接收锁定的命题与候选证明。研究者可以在任何阶段调用它，例如先形式化一个反例中的关键计算。

1. **选择目标。** 优先处理跨章节共用的引理、量词转换、极限交换、依赖信息集的交易决策和有争议的关键步骤。维护必验对象清单，列出目标等级、缺失的库和允许的预算。
2. **独立翻译。** 根据正式原文写 `Spec.lean`。逐项对应原文的空间、类型、量词、范数、可测性、正则性、常数依赖与结论。把弱化、加强或附加前提记为新命题，不能悄悄更改目标来获得通过。
3. **查找前提和证明。** 通过 `lookup` 核对库引理的真实类型。研究 Agent 提供候选 `Proof.lean`。通用自然语言数学仍需人工或外部 Agent 翻译。原型的自动翻译只覆盖第 5 节。
4. **独立构建。** 在空临时目录分别编译 `ArisSpec`、`ArisImplementation`，另启进程导入两者并运行随包的 `lean/Audit.lean`。保留实际命令、退出码和输出。编译错误只退回这份证明。
5. **核查命题和公理。** 检查声明来源、声明种类与封闭类型。结论须直接引用 `ArisSpec.target`，或其表达式与预先定义的目标结构一致。比较过程可拒绝数学上等价但表达方式不同的命题。遇到这种情况，另证等价或按目标导出。对目标和定理分别运行 `collectAxioms`，并保留 `#print axioms`。
6. **语义审查与复用。** 复核者独立比对原文与 Lean 目标，包括辅助定义，标出未覆盖的推论。最后才评估采用范围、贡献、新颖性和适用域。任何一次通过都不会自动写入正式账本。

### 研究者核对表

| 核对项 | 需要留下的记录 |
|---|---|
| 原命题 | 上下文 ID、命题 ID、版本、原文位置、输入摘要 |
| 形式化范围 | 原文符号到 Lean 定义的逐项映射、覆盖的量词、比原命题更强或更弱的地方 |
| 依赖 | 每个非标准假设的来源、库版本、实际传递公理、尚未解决的桥接引理 |
| 决定 | 独立复核者、所审版本及依据、适用范围、失效条件、负责人决定 |

D 级保留 C 级审查，并要求清单内关键对象逐项满足机器检查和语义核对。E 级还需覆盖承诺的全部新定理、依赖链、桥接步骤和最终联合构建。当前原型不签发 D/E 级别，也不代替重大贡献判断和独立盲审。

## 5　逻辑、证据与长期记忆

`lean_logic.py` 把经典命题逻辑的 JSON 树转换成 Lean 的 `Prop`。支持 `atom`、`not`、`and`、`or`、`implies`、`iff`、二元 `xor`、多元奇偶异或 `parity`、多元恰一真 `exactly_one`。三个输入都真时，奇偶异或为真，恰一真为假。输入原子名只保留于映射表，生成的 Lean 标识符使用内部编号。

- 候选分类为恒真时，生成对所有原子命题成立的目标。恒假时，目标为所有原子命题下的否定。
- 两种赋值都存在时，生成一个使公式成立的见证和一个使公式不成立的见证。同一公式的真假仍取决于赋值。
- 只有 Lean 审核成功才输出 `checked_class`。上限为 6 个不同原子、48 个节点、深度 12、每个连接词 8 个参数及展开后 6,500 个字符。量词、函数空间或随机过程需要专门的规格文件。

**证据极性与研究路线分开。** `direct` 表示支持指定结论，`refutation` 表示直接证明其否定，`witness` 表示反例见证，`characterization` 表示性质或等价刻画。极性为案例作者登记的映射，需独立复核。多条证明路径也可以同时成功。证明尝试失败不会生成反证。

`packet --lean-report` 只附紧凑引用。查询时重新计算当前上下文、命题、规格、候选证明、检查器、工具链文件和相关依赖锁的摘要。与记录不符，或记录的核心字段不通过检查时，拒绝复用。图中的演化边 `derived_from` 不传播证伪。`impact` 列出需要复核的候选对象，完整的已采用证明依赖图和自动撤回仍属于后续工程。

## 6　增加一个研究命题

以 `F0@1 / Q0@1` 的另一个证明为例。保持演示原件不变，在新目录中准备两个文件，再生成独立的绑定清单。真实项目先把新命题与范围加入自己的 JSONL 并重建索引。

```bash
mkdir -p lean/f0_alt
cp lean/f0/Spec.lean lean/f0_alt/Spec.lean
cp lean/f0/Proof.lean lean/f0_alt/Proof.lean
python3 lean_bridge.py init demo.sqlite f0_alt F0@1 Q0@1 \
  --profile core --relation refutation --coverage '同一两状态模型的持仓不可行性'
python3 lean_bridge.py verify demo.sqlite f0_alt --out runs/f0-alt-001.json
```

规格定义 `def ArisSpec.target : Prop := ...`，证明模块以 `import ArisSpec` 开头，导出 `theorem ArisProof.result : ArisSpec.target := ...`。文件可包含一并检查的辅助定义与引理。规格采用封闭命题，类型变量在命题内部量化。导入 Mathlib 时使用 `--profile mathlib` 并备好相应模块。当前原型只复制这两个案例文件及审核模块到临时目录。

`init` 不覆盖现有 `case.json`。原始命题、定义或模型条件改变，应登记新版本并重新审查。单独尝试证明可以使用 `verify ... --candidate 文件`。候选文件字节与登记证明不同时，其报告不能直接挂回正式证明。

## 7　如何处理失败

| 实验输入或故障 | 预期结果 | Agent 下一步 |
|---|---|---|
| `lean/negative/wrong.lean` | `PROOF_FAILED` | 看编译诊断，修复证明 |
| `sorry.lean` | `SORRY_REJECTED` | 补全依赖链中的占位证明 |
| `indirect.lean` | `AXIOMS_REJECTED` | 撤去通过中间引理引入的自设公理，提供证明 |
| `changed.lean` | `TYPE_MISMATCH` | 删除偷偷加入的目标假设，原目标保持不变 |
| `other.lean` | `TYPE_MISMATCH` | 证明约定目标，不能用无关的真命题代替 |
| `missing.lean` | `AUDIT_FAILED` | 检查导出的定理名称、种类和来源 |
| 规格构建失败 | `SPEC_FAILED` | 退回翻译和库依赖环节，保留原研究问题 |
| 环境、预算或版本异常 | `UNAVAILABLE`、`TIMEOUT`、`STALE` | 记录故障，修复环境或确认新版本后重跑 |

`verify` 的退出码 0 表示该形式目标检查成功，1 表示本次未通过，2 表示输入、时限或环境等错误。`lookup` 和 `search` 的 0 分别对应 `LOOKUP_ONLY` 和 `ROUTE_FOUND`，均需读取 JSON。`--timeout` 默认每个子进程 90 秒。输出日志只保留每步最后 24,000 个标准输出字符和 6,000 个标准错误字符。

## 8　信任范围

- 仅运行可信来源的 Lean 文件。Lean 模块可以执行代码。临时目录隔离构建产物，未提供系统安全沙箱。来自外部的候选应在无凭据、无写入主工作树权限且资源受限的隔离环境重放。
- 当前公理白名单为 `propext`、`Classical.choice`、`Quot.sound`。实际使用的公理列在每份报告中。对目标和证明的依赖链拒绝 `sorryAx` 及任何其他未列出的公理。无关的声明不在这个结论的审核范围内。
- 本地复核检查 Lean 版本和提交号。Mathlib 使用固定 Git 修订，额外核对工具链文件、清单和五个入口源码的摘要。没有对所有传递依赖、二进制或缓存做供应链认证。报告没有签名，历史记录只能用于定位证据。重要采用决定应从可信输入重新构建。
- 原型未修改上游 ARIS，未接入外部模型或自动投稿。正式部署还需完成工作流接线、复核者身份验证、只读规格管理和对完整依赖闭包的重放。

参考资料包括 [Lean 的公理与计算](https://lean-lang.org/theorem_proving_in_lean4/Axioms-and-Computation/)、[Lake 工程管理](https://lean-lang.org/doc/reference/latest/Build-Tools-and-Distribution/Lake/) 及 [Mathlib 源码](https://github.com/leanprover-community/mathlib4/tree/c44e0c8ee63ca166450922a373c7409c5d26b00b)。
