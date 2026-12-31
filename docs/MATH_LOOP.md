# ARIS Math 持续研究循环

在 Codex 中显式使用 `$aris-analysis --math-loop` 或 `$research-pipeline --math-loop`。
普通问答、论文流水线和 W7 保持各自的启动条件。研究循环以项目为单位保存进度，
每次只派发一个动作。关闭会话后可从最后一次提交继续。默认交互模式不启动后台执行器。

需要自动推导、退修复审或跨会话调度时，见[自主研究指南](MATH_AUTO.md)。显式调用 `auto` 使用指定模型并消耗其额度，`--detach` 启动独立后台进程。

## 两分钟试跑

在仓库目录执行以下命令。`--root` 指研究项目，`--run` 是该项目内唯一的运行名。
请为新题另取名称。重复启动同一运行不能刷新预算。

```bash
python -B tools/aris_math.py --root "trial project" --run first start --backend local --max-steps 6 --question "光滑且关于 u 一致强凸的目标族，最优解映射一致收敛到可微极限，是否蕴含导数逐点收敛？"
python -B tools/aris_math.py --root "trial project" --run first status
python -B tools/aris_math.py --root "trial project" --run first resume
```

本例先搜寻振荡反例，再对另立版本的平方损失求导，预计消耗两步并停在 `WAIT_REVIEW`。
可以用 `--question-file question.md` 替换 `--question` 和题面。文件参数相对当前命令目录解析。
本地计算器支持的数学范围及反事实题见[标量求导说明](LOOP_CALCULUS.md)。超出其语法时使用宿主。
计算器不会对任意自然语言数学题自动签发结论。

项目已安装 Codex 技能时，在项目中使用同一驱动的入口。项目路径可含空格。

```bash
python -B .agents/skills/aris-analysis/scripts/loop.py --run second --brief start --question-file question.md --max-steps 6
python -B .agents/skills/aris-analysis/scripts/loop.py --run second --brief run --backend local
python -B .agents/skills/aris-analysis/scripts/loop.py --run second resume
```

在 ARIS 源码树使用 `skills/skills-codex/aris-analysis/scripts/loop.py`。
复制安装时，保留安装清单及其指向的可信 ARIS 源码树，或将 `ARIS_REPO` 设为该树的绝对路径。
`--groups theory`、`--profile all`、`--all` 都包含此技能。
外部数学知识库独立可选。在安装命令中加入 `--with-knowledge` 或 PowerShell 的 `-WithKnowledge`，
即可接入三个工作流和项目内 `math-rag` 服务。用 `--without-knowledge` 或 `-WithoutKnowledge` 移除接入，保留文献库。
详见[安装方法](../plugins/aris-knowledge/README.md)和[存储分工](../plugins/aris-knowledge/references/schema-and-separation.md)。
Claude hooks 只是可选工具遥测，Codex 研究账本不依赖这些 hooks。

## 轻量模式与完整证据

连续运行默认使用增量调度。`--brief` 放在子命令前，缩短返回给宿主的状态，保留下一项义务、
待对账的动作、停止原因和最新事件节选。原有 Python `Session.status()` 和普通 `status` 仍能返回完整记录。

```bash
python -B tools/aris_math.py --root "trial project" --run first --brief status
python -B tools/aris_math.py --root "trial project" --run first event 1
python -B tools/aris_math.py --root "trial project" --run first --brief export
```

- 任务顶层 `statement` 保留完整原句，`goal` 存放其余元数据。`dependencies` 不再重复当前目标。
  宿主收到修订依据和最近一条相关反馈，以及当前路线所需的前提和证据。`history_steps` 从 1 编号，
  `history_omitted` 表示省略的条数。单条历史回执超过 8 KiB 时，按 `step` 用 `event` 取回原文。
  `event` 还返回目标、来源和输入输出摘要。外部资料和候选反例没有签发权限。
- 每个相关前提各保留一条近期正向和反向候选证据，已审查记录不受该限制。`evidence_omitted`
  表示暂未附带的候选数。用 `snapshot` 查看完整命题图，`event` 或 `export` 查原件。
- 同项目记忆先按上下文和根命题筛选。调度器按完整匹配记录选择路线，派发最多带四条历史节选，
  优先保留失败信息。`memory_omitted` 表示派发省略量。`memory_used` 给出原运行和事件标识。
  需要更多内容时，用相应运行的 `status` 查找事件。不能只凭短摘要通过审查。
- 本地求导执行器从当前题面重算所需的反例和两条推导，逐条比对上次的结果摘要。摘要不符时暂缓。
  未参与当前任务的脚本和 RSI 回放不会自动启动。
- 新版可读取原来的完整派发记录。新派发在账本内用已验证的历史位置重建，调度器版本为 3。自动审查只附当前候选、有关前提和可用检查，排除旧审查意见。
  旧客户端若使用 `task.goal.statement`，请改读 `task.statement`。升级前已派出的动作保留原有回执格式。
  降级前先完成待对账动作并备份整个运行目录。

## 由宿主完成任意题目的研究动作

对不属于本地计算范围的题，先锁定问题。以下为在项目根目录运行的示意。

```bash
python -B .agents/skills/aris-analysis/scripts/loop.py --run general start --question-file question.md
python -B .agents/skills/aris-analysis/scripts/loop.py --run general next
python -B .agents/skills/aris-analysis/scripts/loop.py --run general dispatch
python -B .agents/skills/aris-analysis/scripts/loop.py --run general observe --result result.json
```

`next` 只读。`dispatch` 在 SQLite 提交后才输出任务。宿主读取 `statement`、`context`、
`goal`、`method`、`route`、`dependencies`、`unresolved`、`history`、`memory`、
`references` 和 `budget`，完成当前这一个动作。把收到的 `action_id`、`input_digest`、
`goal_digest`、`context_digest`、`source` 原样放进回执，另给本次回执唯一的 `event_id`。
例如以下是一个回执的结构，示例中的占位值必须用实际任务内容替换。

```json
{
  "event_id": "iteration-001",
  "action_id": "<dispatch.action_id>",
  "input_digest": "<dispatch.input_digest>",
  "goal_digest": "<dispatch.goal_digest>",
  "context_digest": "<dispatch.context_digest>",
  "source": "<dispatch.source>",
  "reply": {
    "type": "counterexample_candidate",
    "target": "<dispatch.target>",
    "detail": "取 n=1，其平方为奇数，故任意整数的平方都是偶数这一说法有反例。",
    "revision_statement": "证明偶数的平方能被 4 整除。"
  }
}
```

宿主在同一调用内持续读取结果。仅当 `status=RUNNING` 时再次派发。支持长连接的宿主可以
用 `run --backend stdio`。驱动器逐行输出 `{"op":"dispatch","task":{...}}`，
每项只收一行 UTF-8 JSON 回执，最终输出状态。先收到任务再计算，禁止预发一整套答案。
断线或超时后先对账。`tests/test_loop_cli.py` 有真实双向进程示例。

| 动作反馈 | 结构及影响 |
|---|---|
| `observation` | 需要非空 `detail` 和稳定的 `source_ref`。用页码、公式号或独立原件区分发现。同一证据的改写不会重复计数。可附 `artifact` 对象 |
| `counterexample_candidate`、`gap` | 可带 `revision_statement`、`revision_scope`、`domain`、`quantifiers`。保留原版，新版单独审查 |
| `decomposition` | 指明 `rule` 和 `subgoals`。已有前提只给 `{"id":"L@1"}`，新前提加 `statement` 和可选 `scope`。全部有材料后仍需审查规则本身 |
| `route_blocked` | 指明当前 `route`。只阻断该路线，优先选取替代路线 |
| `proof_candidate` | 子目标仅提供材料。主目标候选进入待审。附上推导和证据范围 |
| `no_progress` | 扣一次尝试。连续两次无发现切换结构，四次转人工 |
| `negative_finding`、`input_invalid`、`tool_failure` | 分别表示科学负结果、输入无效、执行故障。后两者不增加发现数 |

## 多路线、复用和审查

`start --spec study.json` 允许使用完整图。下面的输入含一个共享引理和两条可选路线。

```json
{
  "context": "Analysis@1", "goal": "Bound@1", "max_steps": 6,
  "snapshot": [
    {"id":"Analysis@1","ctx":"Analysis@1","kind":"context","name":"real","logic":"classical","assumptions":["f differentiable on R","f(0)=0","|f'|≤1"]},
    {"id":"Bound@1","ctx":"Analysis@1","kind":"goal","name":"bound","statement":"|f(x)|≤|x|","quantifiers":["forall x in R"],"scope":"all real x"},
    {"id":"L@1","ctx":"Analysis@1","kind":"goal","name":"regularity","statement":"f is continuous"},
    {"id":"M@1","ctx":"Analysis@1","kind":"goal","name":"MVT","statement":"Use the mean value theorem between 0 and x"},
    {"id":"I@1","ctx":"Analysis@1","kind":"goal","name":"monotonicity","statement":"x+f(x) and x-f(x) are nondecreasing"},
    {"id":"R@1","ctx":"Analysis@1","kind":"route","name":"MVT","head":"Bound@1","needs":["L@1","M@1"]},
    {"id":"S@1","ctx":"Analysis@1","kind":"route","name":"sandwich","head":"Bound@1","needs":["L@1","I@1"]}
  ]
}
```

- `snapshot` 默认输出版本化对象数组，`snapshot --jsonl` 可直接通过管道送给 `routes.py - Analysis@1 Bound@1`。`derived_from` 只描述沿革。
  单路线取全部前提，路线之间允许替代。没有独立起点的回路无法支撑自身。
  `available_routes` 表示可继续探索，`current_reuse` 单列当前是否可引用已审查结果。
- `changed --node L@1 --event change-1` 记录变更。`affected_routes` 和 `downstream_recheck`
  是可能受影响的范围，`invalidated_goals` 单列失去可行路径的命题。不可直接把下游判为假。
- 同一研究目录启动新运行会读取精确匹配的历史条目。内容、量词、上下文或相关路线改变就重新核对。
  `memory_used` 是引用记录。`start --no-memory` 可做同输入对照。记忆只调整优先级。
- 使用 `references` 时，在上下文或命题行填入[知识库](../plugins/aris-knowledge/README.md)的完整
  `reference` 字符串数组。默认库为 `<root>/.aris/knowledge/math_kb.sqlite`。
  来源重新检查后仍只提供文献证据。资料截断、缺失、过期时不得据此签发证明。
- 在 `WAIT_REVIEW` 时把 `handoff.json` 的 `audit_target`、候选推导和输入文件交给
  `proof-checker`。按[回执协议](MATH_REUSE.md)完成真实复审和 Wiki 登记后，用
  `link --node Bound@1 --wiki-goal bound@1 --event audit-1` 绑定。
  `REVIEWED` 只表示这一版的独立回执目前可复用。每次读取重查原件。
  同族 provisional 仍按该运行策略处理，不能替代正式证明或批准 Stable。
  需要 W7 时显式加 `start --w7`，只在新的 `prompts/<run>/math-loop.json` 创建链接。

## 持久化、停止和恢复

- 权威记录为 `.aris/runs/math-loop.sqlite3`，事务内校验每一条事件和运行末尾的摘要。
  `.aris/runs/<run>.math/status.md` 是交接摘要，`handoff.json` 保存记录和待审目标。
  `<run>.json` 延用现有运行阶段和停滞规则。普通运行中不逐轮生成交接文件。
  停止或待审时、W7 初始化时以及显式 `resume` 或 `export` 时会重建交接视图与 `<run>.iterations.jsonl`。
  Markdown 摘要列出最近五步。交接文件的 `events[i]` 保存元数据，完整正文和计算产物在同位置的
  `history[i]`。这些文件表示最近导出时的状态，继续研究前用 `status` 核对当前资格。
  损坏的权威记录拒绝恢复。备份前先暂停写入，保留整个项目的原件。
- 同一次运行在事务间保留已校验的状态，后端计算期间释放数据库写锁。新连接或并发写入后重验前缀，
  新进程从头验证摘要链。每次采用前独立重查 Wiki 原件和文献版本。
  只有显式启动 RSI 回放时才会读取相应研究记录和执行候选评估。
- `start` 支持 `--max-steps`、`--max-failures`、`--seconds`、`--tokens`。
  时间上限包含离线时间。派发即占用一步。耗费未知时保留未知，设置 token 硬限时暂停后续派发。
  `--timeout` 限制单次后端等待。不能用重新启动补充预算。
- `status` 不派发。`resume` 只重建和对账，指定 `--backend` 才会继续。若存在
  `pending`，先按动作 ID 找回原回执，确认未执行或已停止且无可用结果时才执行
  `reconcile --event closed-1 --action-id ID --reason "确认工作进程已退出"`。本地提交幂等，
  外部调用没有恰好一次的承诺。迟到或目标不符的回执保存在 `quarantine`。
- `WAIT_HUMAN` 请求人工方向。`reopen --event direction-1 --reason "改用反证"`
  允许在剩余预算内重启探索，不清除历史和停滞计数，不提供审查权限。
  `cancel --event stop-1` 关闭新派发。`BUDGET` 和 `CANCELLED` 均不可绕过。
- `probe <可信本地脚本> <动作> <输入.json>` 执行一次已明确选择的检查。要求输入中的
  `context` 和 `goal` 与任务一致。检查器必须返回有 SHA-256、状态、待审声明和详细证据的
  结构化报告。只使用可信代码，临时工作目录不提供操作系统级权限隔离。

## 候选规则和回滚

按[公开回放指南](LOOP_RSI.md)运行 `propose`、`replay` 和 `rollback`。
沙盒会恢复原策略文件，保存首次失败样本、回滚摘要及复审名单，不写全局技能。
公开样本只验证这些具体行为。未获得独立盲审和权限隔离的留出验证时不得声称研究能力提升。

## 对比不同版本

```bash
python -B tools/benchmark_math_loop.py --repo . --repeats 5
python -B tools/benchmark_math_loop.py --repo /path/to/other-checkout --repeats 5
```

在同一台机器上使用相同的脚本、题面和环境。`--question-file` 可指定受支持的正弦平方损失题，
同时测余弦变体。`--tokens` 可选，需 `tiktoken` 及 `o200k_base` 词表。分词在计时外进行，
只统计派发给执行器的 JSON 输入，不能作为模型账单。计时从第一次研究动作开始，包含派发、
回执校验和写入，不含初始化、启动 Python 解释器和额外冷读。脚本会逐项检查恢复状态和结果摘要。
