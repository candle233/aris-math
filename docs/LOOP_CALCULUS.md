# 本地执行器能研究哪些参数导数问题

在仓库根目录运行下面的例子。把 `./trial project` 换成项目目录。新题目用新的 `--run` 名称。题面较长时，把 `--question` 和后面的文本替换为 `--question-file problem.md`。

```bash
python3 -B skills/skills-codex/aris-analysis/scripts/loop.py --root "./trial project" --run oscillation start --max-steps 6 --backend local --question "0<h<=1, u,x in R, p,q>0. J_h(u,x)=(u-2*x+3*h^p*cos(x/h^q))^2/2. Determine uniform derivative convergence. x(w)=-2*w^3."
python3 -B skills/skills-codex/aris-analysis/scripts/loop.py --root "./trial project" --run oscillation status
python3 -B skills/skills-codex/aris-analysis/scripts/loop.py --root "./trial project" --run oscillation resume
```

例题只问给定族。执行器分别求显式解的导数、对驻点方程隐式微分、检查复合导数，最后合并为待审候选。查看 `history` 中的 `detail` 可读推导，`artifact` 中保存指数、精确上界和引用。这个例子应得到 `3*h^(p-q)` 和条件 `p>q`。4 次派发后剩 2 步，状态为 `WAIT_REVIEW`，`proof_verdict` 仍为空。`resume` 重建进度，只有显式加 `--backend local` 才会尝试继续尚可派发的研究。

## 输入范围

- 标量平方损失写作 `J_h(u,x)=(u-m*x-c*h^p*sin(x/h^q))^2/2`，也接受 `cos`。把 `m`、`c` 换成有理数，`c` 非零。基线项可省略。参数范围须写明 `0<h<=1, u,x in R`。极限取 `h` 从正侧趋于零。
- 正幂可用符号并声明 `p,q>0`，也可写正整数、有限小数或带括号的分数，如 `h^(3/2)`。解析器接受简单 LaTeX，例如 `\theta`、`\tfrac12`、`\sin` 和 `h^{3/2}`。小数按有理数处理。可选的复合参数形如 `x(w)=-2*w^3`，支持非零有理系数和正整数次幂。
- 题面还可以问一致强凸目标的解映射一致收敛是否蕴含导数逐点收敛。执行器在振荡族中搜索反例，保留被质疑的目标，另立版本研究给定族。抽象问题没有指定族时，执行器选择实轴上的正弦扰动，固定频率幂并增大振幅幂，直至精确导数尺度衰减。修订只覆盖选定特例。

## 如何核对

[scales.py](../skills/aris-analysis/scripts/scales.py) 检查归一化正弦族在 `h=1/n` 时的尺度。连续参数的上界、取等点和不收敛子列由 [calculus.py](../tools/math_loop/calculus.py) 另行推导。两条推导共享标量平方损失、固定正幂、实轴和三角函数锐界。代码也共享三角求导规则，两条推导都需要独立审查。

把例题中的 `cos` 改为 `sin`、再把 `x(w)=-2*w^3` 改为 `x(w)=-2*w`，分别用新运行比较 `jacobian_at_zero` 和 `infers_decay_at_zero`。前者表示映射在原点的导数，后者表示在这个振荡族里，原点处复合导数的收敛是否足以推出振荡项导数幅度趋零。任意函数空间中的相应推论仍需另证。

本地执行器仅识别上述有限语法和部分中英文问法。请在交审前核对冻结的假设、解析出的公式、原始题面和版本范围。识别不了的题面会返回 `no_progress`。若涉及其他函数、额外约束或新的研究目标，可省去 `--backend local`，通过宿主读取派发任务并提交反馈。
