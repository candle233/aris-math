# 优化理论研究规范 · 最优性、可微性与离散化

**ARIS-Math 第七份规范　｜　扩展 1.3　｜　aris-optimization 0.1.0**

当研究对象是可微优化层时，首先拆出四个问题。每个参数下的最优解是否存在且唯一？解映射在哪种意义下可微？离散算子与连续算子如何比较？最终训练梯度能否继承误差界？本插件提供小规模可复算例子与两条新增 Lean 引理。每个主张需要各自的条件和证明。

## 1　选择工作流

| Skill | 启动条件 | 应交付的证据 |
|---|---|---|
| `opt-model` | 要定义优化问题、变量域和假设 | 模型卡、空间与范数、存在性与唯一性分开表述、可行性条件 |
| `opt-kkt` | 要判断一个点或乘子是否可用 | 可行性、驻点、对偶符号与互补松弛残差，适用的充分条件 |
| `opt-duality` | 要给出上下界或解释价格 | 拉格朗日函数、对偶化范围、原始与对偶目标、有效间隙 |
| `opt-sensitivity` | 要对参数求导，特别是活跃集会变化时 | 参数化、左右斜率、有效区间与无法确认的情形 |
| `opt-discretization` | 解与导数位于不同空间或网格 | 提升、限制、残差、稳定因子、逼近误差和缺失的收敛条件 |
| `opt-counterexample` | 怀疑强凸性、唯一性或收敛假设不够 | 原命题、满足前提的见证、破坏结论的具体计算与修正方向 |

研究流程可独立调用。数理金融插件继续负责信息与资金约束、市场出清等金融问题。两个插件可各自安装。联合计算、研究记忆和 Lean 4 的重放入口随整个原型提供。

## 2　运行方法

以下命令在 `ARIS-Math-Memory-Demo.zip` 解压后的 `aris-math-memory` 目录执行。先用 Python 3.10 或以上版本运行，保留隐藏目录。独立的计算脚本只用标准库。

```bash
P=plugins/aris-optimization
python3 "$P/scripts/optimize.py" model "$P/examples/interior.json"
python3 "$P/scripts/optimize.py" kkt "$P/examples/interior.json"
python3 "$P/scripts/optimize.py" sensitivity "$P/examples/interior.json"
python3 "$P/scripts/optimize.py" discretization "$P/examples/lift.json"
python3 joint_research.py portfolio examples/portfolio.json --gamma 2
python3 -m unittest -v test_optimization
```

要看反例，可以分别运行以下命令。它们预期返回 1。

```bash
python3 "$P/scripts/optimize.py" duality "$P/examples/wrong-price.json"
python3 "$P/scripts/optimize.py" counterexample "$P/examples/kink.json"
python3 joint_research.py market plugins/aris-finance/examples/market-wrong.json
```

状态和细节保存在 `status` 与 `detail`。退出码 0 表示所选检查完成且没有该项的负向标记，1 表示发现问题、反例或仍需复核，2 表示输入或环境错误。`proof_verdict` 为空。反例程序找到有效折点时返回 1，脚本调用者应读取 JSON。

### 可选的客户端加载

**Claude Code** 可以只在本次会话中加载优化插件。

```bash
claude plugin validate ./plugins/aris-optimization
claude --plugin-dir ./plugins/aris-optimization
```

示例任务为“/aris-optimization:opt-sensitivity 核对 kink.json 的两个单侧斜率，解释活跃集在哪里改变，并列出隐式微分还缺什么条件”。

**Codex CLI** 使用本地来源安装。未注册本套件时，在解压根目录执行下列命令。若已有同名来源，先检查来源是否指向本版目录，避免重复注册或直接覆盖其他项目。

```bash
codex plugin marketplace add "$PWD"
codex plugin add aris-optimization@aris-math-local
codex plugin list --marketplace aris-math-local
```

可另行启用 `aris-finance@aris-math-local`。本地目录以两个插件各自的清单和共享工作流为准。客户端的模型会话触发效果与命令行脚本的正确性要分开评估。

## 3　精确二次规划

求解器限于以下可分严格凸模型，含一个总量等式和逐坐标区间。

$$
\min_x f(x)=\sum_i\bigl(a_ix_i^2/2-b_ix_i\bigr),\quad
\sum_i x_i=B,\quad l_i\le x_i\le u_i,\quad a_i>0.
$$

输入 `kind=box-budget-v1`。`context` 和 `goal` 是带版本的 ID。`budget` 是总量，`terms` 的每一行含 `id, a, b, lower, upper`。可另给 `candidate`、`price`、`direction` 和正的 `step`。向量使用坐标名到数值的映射。输入数值为整数、分数字符串或小数字符串。模型以有理数精确计算，拒绝浮点 JSON 数字、重复键、未声明的字段及不可行的总量。上限为 128 个变量。不要把稠密协方差矩阵静默改成对角矩阵。

### 如何复核求解器

等式乘子取 $p$，对应项是 $p(\sum_i x_i-B)$。每个坐标的极小点为

$$
x_i(p)=\min\{u_i,\max\{l_i,(b_i-p)/a_i\}\}.
$$

把所有 $b_i-a_i u_i$ 和 $b_i-a_i l_i$ 排序。总量是连续非增的分段仿射函数。程序在断点上搜索，在相邻断点内精确插值。若存在价格平台，报告一个满足等式的价格。原始解唯一不保证价格唯一。

对指定候选点，检查 $a_i x_i-b_i+p-\mu_i+\nu_i=0$、$\mu_i,\nu_i\ge0$ 与两端互补松弛。程序用约化梯度的正负部分构造上下界乘子，另核对原始约束。未给候选点或价格时分别使用求解器结果，并在输出中标明来源。

只对偶化总量等式，保留区间。对偶值为

$$
g(p)=\sum_i\min_{l_i\le z\le u_i}
  (a_iz^2/2-b_i z+pz)-pB.
$$

仅在原始点可行时报告 $f(x)-g(p)$。样例的总量为 1，两项参数 $(a_i,b_i)$ 分别为 $(2,1)$ 和 $(1,0)$，区间均为 $[0,1]$。

| 文件 | 关键结果 | 可作的判断 |
|---|---|---|
| `interior.json` | $x=(2/3,1/3)$，$p=-1/3$，间隙 0 | 给定点和价格通过 |
| `nonoptimal.json` | $x=(1/2,1/2)$，间隙 $1/24$ | 可行但非最优 |
| `wrong-price.json` | 原始点仍取最优解，给定 $p=0$，间隙 $1/12$ | 给定乘子错误，不能据此否定原始点 |
| `infeasible.json` | 总量为 $2/3$，间隙为空 | 先处理可行性 |

### 新增 Lean 引理一

`BOX@1 / KKT@1` 对任意有限指标集和实系数证明上述 KKT 条件的充分性。给出可行点与满足条件的乘子后，任一不同的可行点都有更高的目标值。证明将差值分成严格正的二次项、非负的边界项和总和为零的等式项。它没有形式化程序实现、乘子存在性或任一实际数据集的输入映射。

## 4　灵敏度与反例

固定曲率、总量及区间，只扰动 $b(t)=b+t d$。分析的是求解器计算的最优点，错误的候选点单独报告。程序在左右两侧分别求解，寻找一段可以用仿射插值验证的区间。

对移动坐标，两个端点的约化梯度都须为零。保持内点不变的坐标也须满足这一条件。留在同一边界的坐标，约化梯度在两端均须满足相应符号。固定区间只有一个点时无需限制符号。因驻点条件和等式约束沿插值仿射变化，这些检查可确定该段上的解。若起始步长跨过其他折点，则每侧最多缩小 24 次，仍不能确认时返回 `LOCAL_ANALYSIS_UNRESOLVED`。

在 `kink.json` 中，$a_1=a_2=1$，$b=(1+t,0)$，$x_1+x_2=1$，两个坐标均在 $[0,1]$ 内。消去 $x_2$ 后得

$$
x_1^*(t)=\min\{1,\max\{0,1+t/2\}\},\qquad x_2^*(t)=1-x_1^*(t).
$$

因此零点左导数为 $(1/2,-1/2)$，右导数为 $(0,0)$。这直接反驳了“严格凸、参数仿射即可保证解映射处处可微”。两侧都相等也只说明该单参数路径在该点可微。未对一般方向、Fréchet 可微性或训练梯度作出结论。

## 5　函数空间与离散化

### 新增 Lean 引理二

固定一个离散层级和参数点。设 $P,X,X_h,Y_h$ 为实赋范空间，$A:X_h\to Y_h$ 为有界线性同构。$B:P\to Y_h$、$D:P\to X$、$I:X_h\to X$、$R:X\to X_h$ 为有界线性算子。置 $D_h=-A^{-1}B$。

`LIFT@1 / ERR@1` 的 Lean 声明允许空间维数不同。先作恒等分解，再估计

$$
\begin{aligned}
I D_h-D &= -I A^{-1}(B+A R D)+(I R D-D),\\
\|I D_h-D\| &\le \|I\|\|A^{-1}\|\|B+A R D\|+\|I R D-D\|.
\end{aligned}
$$

**要得到收敛结论，仍有三项证明义务。** 先证明 $D,D_h$ 的确是所研究解映射的导数。再证明稳定因子与残差之积、以及逼近误差按所需方式趋零。最后为统一收敛说明常数和参数集的依赖。若训练还涉及损失、参数化和伴随，必须另证相应的链式法则与误差传递。

### 两个数值对照

`kind=lifted-v1` 提供 `A, B, D, I, R` 五个非空矩阵，行列均不超过 16。矩阵用行列表表示。计算采用有理数消元和诱导无穷范数，即最大绝对行和。矩阵范数的选择不替代应用中的函数空间范数。

| 文件 | 计算结果 | 解释 |
|---|---|---|
| `lift.json` | $D_h=3/4$，提升误差 $1/4$，上界 $1/2$ | 比较一维近似与二维目标 |
| `unstable.json` | 残差 $1/1000$，逆范数 1000，实际误差 1 | 小残差可能被逆算子放大 |

若要检验“只要残差趋零就有导数收敛”，可把第二例扩展为标量族 $A_h=h,B_h=0,D=I=R=1$，其中 $h>0$。残差是 $h$，而误差恒为 1。这个手算族说明还需控制稳定性。本版脚本只核验单个实例。

## 6　两个插件如何交叉核对

完整项目的 `joint_research.py` 显式调用两个插件的 Python 计算程序。给定同一版本的输入，保留原提案、计算出的解和金融复算。只在完整项目中运行联合入口，两个插件的独立工作流不互相依赖。

### 单期投资组合

`examples/portfolio.json` 为合成示例。零初始财富、零利率、无费用、交易前不能区分状态。设风险资产名义持仓 $z=S_0q$，现金头寸 $c=-z$，单期超额收益率 $r=S_1/S_0-1$，均值 $m$、方差 $v>0$。风险厌恶系数为 $\gamma>0$。目标为最大化 $mz-\gamma vz^2/2$。

令优化变量为 $(z,c)$，总量为零，两项曲率均设为 $\gamma v/2$，线性系数为 $(m,0)$。代入 $c=-z$ 后，最小化目标恰为原效用的负值。由资产数量上限 $L$ 得名义上下界为 $\pm S_0L$。金融插件复核数量、初始预算、可观测性和各状态终值。联合入口再用这些终值重算期望和方差。

样例取 $S_0=1$、终值等概率取 $3/2$ 与 $3/4$，$\gamma=2$。得到持仓 $4/9$、现金 $-4/9$、期望盈亏 $1/18$、盈亏方差 $1/36$、目标效用 $1/36$。这些仅是合成模型的算术结果。存在可区分的事前信息、非零入场费用或零方差时，本入口拒绝套用该化简。

### 二次市场

对 [数理金融规范](MATHEMATICAL_FINANCE.md) 的二次价格接受者模型，取 $a_i=\gamma_i,b_i=v_i$，令总量等于供给，等式乘子为价格。按给定价格核对个体最优和出清，再核对相同原始点与价格的 KKT 条件。两项一致后另行生成修正候选并复查。`market-wrong.json` 保留 `ORIGINAL_REJECTED`，不能用修正候选掩盖原始失败。

## 7　证据、复核与重放

只读记忆使用已有的 `memory.py`。构建时请使用独立的缓存文件名。历史报告无签名，查询引用不会重跑 Lean，也不自动把一般性引理绑定为数值代码的证明。

```bash
python3 memory.py build demo.jsonl demo.sqlite
python3 joint_research.py portfolio examples/portfolio.json --gamma 2 --db demo.sqlite
python3 joint_research.py discretization plugins/aris-optimization/examples/lift.json --db demo.sqlite
python3 memory.py packet demo.sqlite BOX@1 KKT@1 --lean-report reports/kkt.json
python3 memory.py packet demo.sqlite LIFT@1 ERR@1 --lean-report reports/lifted.json
```

在固定的 Lean 4.19.0 和 Mathlib 环境重新编译。依赖准备见 [形式化规范](LEAN4_FORMALIZATION.md) 第 3 节。保存报告时应使用新文件名。

```bash
python3 lean_bridge.py verify demo.sqlite kkt --out runs/kkt-001.json
python3 lean_bridge.py verify demo.sqlite lifted --out runs/lifted-001.json
ARIS_REQUIRE_FULL=1 python3 -m unittest -v
```

联合输出中 `separate_theorem` 单列一般引理。调换两份报告必须触发 `STALE_OR_INVALID`。参数变动后重新计算数值报告，保留新的输入与程序摘要。要把某个具体模型宣称为端到端形式化结果，需另证原始语义、化简等价、实例前提和结论。当前版本没有自动签发此类批准。
