---
name: opt-duality
description: "Audit weak and strong duality, dual bounds and primal-dual gaps. 适用于拉格朗日对偶、最优值界、价格解释与约束松弛。"
---

# 核对对偶间隙

1. 推导拉格朗日函数，指明哪些约束被对偶化、哪些保留在定义域中。写出乘子的符号与对偶函数有效域。记录目标方向、是否达到和强对偶所需前提。
2. 对这里的最小化模型，只对偶化总量等式。在盒子内分别求 min(fᵢ(xᵢ)+p xᵢ)，加总后减 pB。仅对原始可行的 x 报告 f(x)−g(p)。
3. 将非零间隙分解为原始候选和乘子两方面核查。对照 interior、wrong-price 和 infeasible。不可行时不把原目标与对偶值的差记为有效间隙。
4. 输出所用价格、上下界、精确间隙、使用的可行性前提及未解决的强对偶问题。只有在给定市场模型的个体一阶条件和出清等式完全对应时，才给出价格解释。

## 运行有限对照

按本文件位置解析[计算程序](../../scripts/optimize.py)与[合成样例](../../examples/wrong-price.json)。将 `PLUGIN` 指向当前 Skill 目录向上两层的插件绝对路径。

```bash
python3 "$PLUGIN/scripts/optimize.py" duality "$PLUGIN/examples/wrong-price.json"
```

针对研究输入，另存项目内的 JSON。读取 `status` 和 `detail`，退出码 1 表示存在待处理的结果或找到反例，2 表示输入无效。超出程序范围时继续数学分析，列明待核查步骤。保留输入版本、计算与证明的区别。不得在插件缓存内写入项目数据或自动批准结论。
