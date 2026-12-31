---
name: opt-counterexample
description: "Falsify claims about optimality, uniqueness, regularity or derivative convergence. 适用于优化反例、必要假设检验、强凸但不可微及导数不收敛。"
---

# 构造优化理论反例

1. 写出原命题和精确否定，逐项锁定前提及量词。区分反例、证明缺陷、无法核验与条件改写。
2. 如目标是“严格凸且参数仿射就有可微解映射”，从两个变量、一个等式和盒约束开始。手算活跃集切换与左右导数，再重放 kink。保留满足正曲率与唯一解的依据。
3. 如目标是“一致解收敛推出导数收敛”，使用项目的 T@1 振荡见证，另核对 T@2 特例。两者的假设和结论分别记录。不要把前者的反证转移到后者。
4. 删除或恢复一条假设后重新登记版本。记录哪条条件阻断了旧见证，仍需单独证明修正版。没有找到局部折点只说明本次没有见证。

请列出原始前提、满足它们的计算、失败结论、最小见证和下一项待证命题。

## 运行有限对照

按本文件位置解析[计算程序](../../scripts/optimize.py)与[合成样例](../../examples/kink.json)。将 `PLUGIN` 指向当前 Skill 目录向上两层的插件绝对路径。

```bash
python3 "$PLUGIN/scripts/optimize.py" counterexample "$PLUGIN/examples/kink.json"
```

针对研究输入，另存项目内的 JSON。读取 `status` 和 `detail`，退出码 1 表示存在待处理的结果或找到反例，2 表示输入无效。超出程序范围时继续数学分析，列明待核查步骤。保留输入版本、计算与证明的区别。不得在插件缓存内写入项目数据或自动批准结论。
