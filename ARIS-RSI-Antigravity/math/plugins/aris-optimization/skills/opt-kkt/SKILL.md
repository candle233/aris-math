---
name: opt-kkt
description: "Verify optimality and distinguish a bad certificate from a nonoptimal primal point. 适用于 KKT、驻点、互补松弛、乘子、凸优化与最优性证明。"
---

# 核验 KKT 最优性

1. 明确等式与不等式的符号方向。按原始可行、对偶可行、驻点、互补松弛四项核验。假设 KKT 必要时指明约束资格。讨论充分性需指出所用凸性或其他定理。
2. 对可分二次目标 aᵢxᵢ²/2−bᵢxᵢ，使用 p(∑xᵢ−B)、μᵢ(lᵢ−xᵢ) 与 νᵢ(xᵢ−uᵢ)。输出每个坐标的乘子和残差。检查固定坐标 lᵢ=uᵢ 和乘子不唯一的情形。
3. 同时报告 candidate_equals_solution、price_source 和 certificate.valid。给错等式乘子可以使最优点的证书失败。候选向量缺失时，计算器会自行求解，明确标为求解器构造。
4. 需要形式核验时，将有限指标、正曲率、可行性与给定乘子逐条对照项目的 BOX@1 / KKT@1。独立核查证书存在性和从投资组合到二次规划的映射。

金融任务可在完整项目中用 joint_research.py market 对照金融插件的出清和个体最优。保留被拒的原提案，另存修正方案。

## 运行有限对照

按本文件位置解析[计算程序](../../scripts/optimize.py)与[合成样例](../../examples/nonoptimal.json)。将 `PLUGIN` 指向当前 Skill 目录向上两层的插件绝对路径。

```bash
python3 "$PLUGIN/scripts/optimize.py" kkt "$PLUGIN/examples/nonoptimal.json"
```

针对研究输入，另存项目内的 JSON。读取 `status` 和 `detail`，退出码 1 表示存在待处理的结果或找到反例，2 表示输入无效。超出程序范围时继续数学分析，列明待核查步骤。保留输入版本、计算与证明的区别。不得在插件缓存内写入项目数据或自动批准结论。
