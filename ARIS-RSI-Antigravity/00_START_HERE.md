# ARIS · 交给 Antigravity 的 RSI 改进包

**使用方法**　完整解压，在 Antigravity 中打开包含本文件的文件夹。把下面这段话交给它。完整任务和评估材料都在本地，不需要先安装插件。

> 请先读根目录的 `ANTIGRAVITY_PROMPT.md` 和 `handoff/ACCEPTANCE.md`，直接执行。先复现基线，再在 `work/aris/` 修改 Workflow M。除修复日志问题外，至少做一轮从失败经验到下一轮研究的配对实验，验证能拒绝有害升级并可回滚。交付实际代码、可重放补丁、逐题对照和中文报告。不要改正式安装、发布或自批。

## 材料在哪里

| 路径 | 角色 |
|---|---|
| [执行提示词](ANTIGRAVITY_PROMPT.md) | 本轮任务和授权范围。数学规范里其他阶段的委派示例仅作参考 |
| [实验与验收](handoff/ACCEPTANCE.md) | 错误复现、两轮研究、数学验证、A27–A30 和回滚 |
| [制包基线](handoff/baseline.json) · [数学完整测试记录](handoff/math-full.log) | 两份实测结果，分别反映 Workflow M 公开检查和原型回归 |
| [事件输入](handoff/hook_cases.jsonl) · [研究案例](handoff/research-cases.jsonl) · [治理用例](handoff/governance-cases.jsonl) | 合成 hook 输入、14 条真实本地 CLI 输出摘要、11 条待实现的模拟治理用例。没有独立保留答案 |
| [工作流](aris/skills/meta-optimize/SKILL.md) · [应用边界](aris/skills/meta-apply/SKILL.md) | 上游快照中的 Workflow M。主线和 Codex 镜像保留原文 |
| [数学原型](math/README.md) · [开发规范](math/docs/IMPLEMENTATION_PLAN.md) | 金融与优化两个插件、12 项技能、逻辑与依赖、记忆、8 个 Lean 案例和 7 份规范 |

## 可复现的操作

建议使用 Linux、macOS 或 Windows 的 WSL，准备 Python 3.11+、Bash 和 Git。制包测试使用 Linux 与 Python 3.12。基础命令不依赖外部 Python 包。完整 Lean 验证另需已有的固定工具链。请逐行运行，首行发现问题时退出 1 是预期现象。

```bash
python3 handoff/run.py baseline
python3 handoff/replay.py
python3 handoff/run.py prepare
# 此时让 Antigravity 在 work/aris/ 中修改和新增测试
python3 handoff/run.py candidate
python3 handoff/run.py export
```

- `baseline` 与 `candidate` 先校验原始材料，再用临时 HOME、临时项目和本地合成输入做相同检查。输出写到 `out/`，每次生成新文件。退出 0 仅表示公开项通过，1 表示存在未通过项，2 表示运行不完整。快速数学测试有意跳过依赖外部 Lean 的 7 项。脚本不提供操作系统级安全隔离，只运行你已检查并信任的本地代码。
- `prepare` 只创建一次候选副本，拒绝覆盖。`candidate` 复用原版的 3 个测试文件以防比较基准漂移，新增测试必须另跑。`export` 用 Git 在临时副本生成和重放差异，输出 `out/candidate-*.patch`。有未通过项也能导出供审查的草稿。导出前检查变更路径与文件内容，排除私有数据。
- 正式使用须另做独立评估与人工确认。没有真实跨家族审查、没有独立保留集，也未变更任何真实安装。不要把公开用例或模拟审批当成这些环节的证据。

## 版本和范围

`aris/` 来自 [candle233/aris-math 固定提交 dd23f0a](https://github.com/candle233/aris-math/tree/dd23f0aa5f9af8d2c32b2a8d5e664201bacd6bec)，保留 [MIT 许可](aris/LICENSE)。只收录 390 份与工程对照有关的原始文件，包括主线 57 项技能、镜像、工具和部分上游测试。未收录 Git 历史、全部外部桥接器、图像、文章、论文样本或完整上游 CI。不能用这个目录覆盖整个仓库。移植前在目标分支核对版本与变更文件。

`math/` 保留之前的 ARIS-Math 研究原型 122 份原始文件。两个来源仍是独立目录，联动工作留给本次候选实现。[清单和内容摘要](handoff/sources.json) 用于复现和发现意外修改，不授予发布权限。
