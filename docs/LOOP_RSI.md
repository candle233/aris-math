# 从数学研究事件提议并检验规则

在已启用研究循环的项目中，显式调用 `/meta-optimize --research-run squares`，把
`squares` 换成研究运行的 ID。普通用法不变。这条路径直接读项目的研究日志，
不需要 Claude hooks、联网、模型或全局日志。它只生成本地提案和公开回归结果。
`/meta-apply` 不接收这个目录中的文件。

## 运行与复查

从项目根目录执行以下命令。已安装 Codex 版时可以从安装清单取得仓库路径。
源码环境也可以直接把 `ARIS_REPO` 设成可信的 ARIS 仓库绝对路径。

```bash
ARIS_REPO=$(awk -F '\t' '$1=="repo_root"{print $2; exit}' .aris/installed-skills-codex.txt)
RSI="$ARIS_REPO/tools/meta_opt/loop_governance.py"
python3 "$RSI" propose --root "$PWD" --run squares
python3 "$RSI" replay --root "$PWD" --run squares
python3 "$RSI" rollback --root "$PWD" --run squares --changed Claim@1
```

`propose` 和 `replay` 都可以重复写 `--run`，合并指定运行。每次读取当前已提交的研究事件。
多个参数重复指定同一运行不会增加发现数。每次命令都在项目的
`.aris/meta/rsi/trial-*/` 建独立目录，输出 JSON 的 `directory` 给出确切路径。
提案含研究原文和来源，仅留在本地。拒绝、无可用证据及回滚失败时返回 1。输入错误返回 2。

| 研究信号 | 建议检查 | 可被反例推翻的目标 |
|---|---|---|
| 未解决的候选反例 | `challenge` | 暂停采用被质疑的确切版本，允许另审修订版 |
| 路线已受阻 | `route` | 前提未变时不重复采用失败路线，保留独立路线 |
| 时间线检查报 `TIMELINE_BLOCKED` | `window` | 即使汇总时间合规，也逐条核对样本是否晚于决策时刻 |
| 观察、其他负发现、推导缺口、分解或候选证明 | `scope` | 缺前提时拒绝复用，前提满足时允许送审 |
| 出现有效发现且读取过先前记录 | `memory` | 阻断版本错配，核对当前目标与记录版本 |

`proposal.json` 保存触发事件、上下文、目标和来源。执行故障、无进展、输入无效及重复发现
不产生候选。读取过记忆只说明存在引用，不能据此推断记忆导致改善。测试进程只收到合成
记录、预定义检查名与预算。提案中的文本、程序和命令均不会被执行。

## 如何读配对结果

公开样本检验的是复用筛查规则。基线覆盖上下文、目标摘要、依赖状态、可用时间、
审查覆盖、独立性和已有反证。候选在这些检查前加上提议规则。另用删去时间检查的
短流程做负对照。三个分支共享相同的合成输入，逐题轮换执行顺序，共用实测的基线。
每次用新的 Python 进程和临时工作目录，预算为 12 次检查、3 秒。父进程收齐结果后评分。
程序测量检查次数和经过时间，不调用模型，token 数记为未知。

- `plan.json` 保留公开测试计划，`report.json` 给出计划摘要、每对输入摘要、各项检查轨迹、
  停止原因、误放、误拒、重复失败、执行成本和超时。用 `trigger_refs` 回查来源。
- `negative_control.new_false_passes` 单列短流程新增的误放。任何关键误放都会否决，
  即使耗时减少或完成量增加。失败样本另存于 `failure.json`。覆盖不足、预算或环境不匹配
  都会阻断正向结论。候选筛查的 `allow` 表示可以继续送审，证明裁决仍为空。
- 评分逻辑和答案不写入执行目录。所有进程仍在同一系统账号下运行，未验证权限隔离。
  `holdout_isolated=false`，这些公开样本不能证明泛化或实际研究能力改善。已暴露样本族
  会留下隔离标记。独立留出集的记录与评估方法见 [配对测量说明](../tools/meta_opt/README.md)。

## 回滚与权限

`rollback` 仅读取指定运行的依赖快照，推演一次“依赖已变却继续采用”的故障。
程序在新目录备份测试策略为 `prior.json`，切换 `active.json`，确认复现误放后恢复并重新
计算文件摘要。比对 `decision.json` 中的 `before_sha256` 和 `restored_sha256`。
`candidate.json`、`snapshot.json`、`failure.json` 保留故障现场。恢复失败时查看
`ROLLBACK_FAILED` 和 `reason`，保留该目录，勿将其中任何文件作为生产配置。

`recheck.json` 中的 `review_candidates` 包含可能受影响的下游，`lost_witness` 列出
失去快照证明路线的命题，`surviving_witness` 指明仍有独立路线的命题。版本沿革
不传播失效。快照只用于本地推演，实际复用时仍须检查原件。演练不会改动原运行。

命令行没有审批、发布或改写 Stable 的操作。人工必须单独选择精确目标，核对变更与
备份，并获得全新的独立审查。缺审、来源未知、同族审查、目标变化和不可恢复的备份
均不能满足严格晋级条件。原有 Codex 人工触发的 provisional 流程独立保留。
测试中的模拟审查只检查沙盒行为，无法签发生产回执。

可在仓库根目录运行 `python3 -B -m pytest -q -p no:cacheprovider tests/test_loop_governance.py`，
复核两个方向的对照、权限来源、文件摘要及回滚失败处理。
