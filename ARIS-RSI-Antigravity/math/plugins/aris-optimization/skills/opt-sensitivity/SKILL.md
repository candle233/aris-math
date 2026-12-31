---
name: opt-sensitivity
description: "Differentiate solution maps and audit active-set changes. 适用于优化层、隐式微分、解映射、方向导数与活跃集切换。"
---

# 核对参数灵敏度

1. 说明求导对象、参数方向、导数概念、范数以及近似解误差。隐式微分要先检查可微性和线性化的可逆性或给出替代条件。
2. 分析可能改变的活跃集。对一维参数 b(t)=b+t d，计算器分别找左右区间，验证区间端点的乘子可行性与沿线段的驻点条件。核对左右斜率和实际步长。
3. 只有两侧均找到有效区间且斜率相同，才报告该单参数路径的导数。若未能验证区间，保留未决状态。斜率不同则给出两个方向和发生切换的坐标。请勿外推到一般 Fréchet 可微性。
4. 输出原解、参数化、左右斜率、退化条件和未决步骤。若关心网格细化，独立检查连续与离散的导数是否可比，并交给离散化工作流。

## 运行有限对照

按本文件位置解析[计算程序](../../scripts/optimize.py)与[合成样例](../../examples/interior.json)。将 `PLUGIN` 指向当前 Skill 目录向上两层的插件绝对路径。

```bash
python3 "$PLUGIN/scripts/optimize.py" sensitivity "$PLUGIN/examples/interior.json"
```

针对研究输入，另存项目内的 JSON。读取 `status` 和 `detail`，退出码 1 表示存在待处理的结果或找到反例，2 表示输入无效。超出程序范围时继续数学分析，列明待核查步骤。保留输入版本、计算与证明的区别。不得在插件缓存内写入项目数据或自动批准结论。
