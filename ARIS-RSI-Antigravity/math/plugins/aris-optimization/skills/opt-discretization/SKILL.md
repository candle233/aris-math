---
name: opt-discretization
description: "Compare differentiation and discretization in function-space optimization. 适用于算子学习、变空间误差、稳定性、逼近与梯度一致性。"
---

# 核对函数空间离散化

1. 分别写出连续问题、离散问题、参数空间、提升 I 与限制 R。标出每一个映射的定义域和值域、采用的范数和比较方式。不能直接相减不同空间中的元素。
2. 给出 D 的来源，检验 D_h=−A_h⁻¹B_h 是否真的是求导结果。将提升后误差分成稳定因子乘残差与逼近误差，分别列出界、收敛方式和参数一致性。
3. 对有限矩阵运行 lift 和 unstable。前者展示跨空间比较，后者展示小残差可能被逆算子放大。程序使用诱导无穷范数，不能将输出直接解释为 L² 或加权网格范数。
4. 在完整项目中对照 LIFT@1 / ERR@1 的 Lean 引理。推导收敛还要控制网格族和参数集。若要得到训练梯度，增加损失与组合映射的链式法则、伴随与稳定性审计。

交付误差分解、尚缺的证明、最危险的一项假设和可复核的边界例。单一网格计算不能证明渐近结论。

## 运行有限对照

按本文件位置解析[计算程序](../../scripts/optimize.py)与[合成样例](../../examples/lift.json)。将 `PLUGIN` 指向当前 Skill 目录向上两层的插件绝对路径。

```bash
python3 "$PLUGIN/scripts/optimize.py" discretization "$PLUGIN/examples/lift.json"
```

针对研究输入，另存项目内的 JSON。读取 `status` 和 `detail`，退出码 1 表示存在待处理的结果或找到反例，2 表示输入无效。超出程序范围时继续数学分析，列明待核查步骤。保留输入版本、计算与证明的区别。不得在插件缓存内写入项目数据或自动批准结论。
