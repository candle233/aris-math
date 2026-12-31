# 数学理论研究的自动运行与退修

`auto` 适合把一条明确的猜想交给模型推导、寻找反例、拆分引理和复核。每次模型调用都重新启动一个进程。主问题和引理的候选证明、反例都要通过一次新的审查，发现缺口时自动把问题清单和上一版全文交给研究者。研究者提交完整修订，下一次审查重新检查该版本。

## 第一次运行

从仓库根目录执行。需要 Python 3.10+，默认后端为已登录、支持 `exec --ephemeral` 的 Codex CLI。也可以选择下面的本地程序接口。每次运行使用独立的项目目录和运行名。Windows PowerShell 与常用 Unix shell 都可以执行以下单行命令。

```powershell
python -B tools/aris_math.py --root "studies" --run compact --brief auto --question "设 H 为实 Hilbert 空间，T 是 H 上的紧线性算子。证明 x_n 弱收敛于 x 蕴含 Tx_n 在范数下收敛于 Tx。" --context-id FA@1 --max-steps 16 --max-repairs 3 --directions 1 --seconds 3600
```

显式调用 `auto` 会把研究任务、相关证据、选中的文献片段和证明发给配置的模型，消耗账户额度。默认 Codex 使用临时工作目录、只读沙箱和全新会话，禁用内置网页搜索及子代理。它会使用已有登录。全局客户端指令也可能占用输入额度。首次使用建议加 `--batch 2` 观察用量。普通 `start`、`status` 和 `resume` 不会自动调用模型。

- 题面可改用 `--question-file question.md`。重复使用 `--assumption` 固定已知条件。复杂命题图使用 [研究运行指南](MATH_LOOP.md) 中的 `--spec`。新建通用任务时自动使用通用数学上下文。
- 有现成证明时，第一次运行加 `--draft-file draft.md`。草稿按第一步记入账本，随后直接审查。首个目标必须是主命题。已有运行停在候选证明待审时，可以仅指定原目录和运行名执行 `auto` 接手。
- `--model` 和 `--review-model` 可分别指定两个 Codex 调用的模型。默认使用 CLI 选择的模型。同族的独立会话只提供内部复核意见。需要另一种审查后端时使用 `--review-command`。
- `--max-repairs` 默认为 3，设置为 0 仍会审查，发现缺口即停止。退修时不能修改原命题的定义域、量词或结论。若命题为假，应给出反例。
- `--directions` 默认为 0。设为 N 时，主问题内部审查通过后，模型提出相邻猜想、逆命题或边界例，并给出研究价值和可行性的理由。调度器去除与已有命题同文的候选，按两项评分的乘积降序选取，平分时优先研究价值较高者。每个方向创建新目标并从反例检查开始，最多延伸 N 次。分数是模型估计，尚需另行查新。
- 已建立项目数学库时，首次调用可加 `--local-literature`。每步从 `.aris/knowledge/math_kb.sqlite` 只读检索至多三条提示，核对量词顺序和已声明的 `model_context` 条件。检索不请求远程嵌入服务，命中片段会随任务发给执行模型。缺省关闭。提示仅用于检查假设和判断方向重合，正式引用仍须回查原件。
- 当依赖图有多层时，`route_path` 保存从根到当前边的路线，`route` 标识真正执行的边。否定子路线时保留其余可行方案。子引理需要先通过内部审查，才会用作合并证明的材料。

## 后台、暂停与恢复

```powershell
python -B tools/aris_math.py --root "studies" --run night --brief auto --question-file question.md --max-steps 80 --seconds 28800 --max-repairs 3 --directions 6 --timeout 300 --interval 15 --detach
python -B tools/aris_math.py --root "studies" --run night --brief status
python -B tools/aris_math.py --root "studies" --run night event 2
python -B tools/aris_math.py --root "studies" --run night --brief export
```

`--detach` 返回后台进程号和日志路径。主机需要保持运行。进程通过文件锁独占本次自动调度，SQLite 事务保护每次派发和回填。`worker.json` 记录最近一次工作阶段与时间，`worker.log` 记录后台输出。用 `status` 读取权威状态。工作中的动作会显示为 `pending` 和 `reconcile_pending`，有活跃进程时请等待该动作返回。

| 选项或状态 | 含义 |
|---|---|
| `--batch N` | 最多执行 N 个动作后暂停，剩余进度保留。省略时持续到停止条件 |
| `--interval S` | 两次派发之间等待 S 秒，默认 0。等待期间会检查取消和时间上限 |
| `--max-steps N` | 新自动任务默认 24 步，上限 1000。审查、修复、提议、失败均占预算。已有任务沿用原预算 |
| `--seconds S` | 自启动以来的总时间，包含离线时间。允许跨天，不保证运行到截止时刻 |
| `--timeout S` | 单次推理默认 300 秒。超时后先核对原进程，不盲目重发 |
| `--tokens N` | 按返回的输入和输出用量记账。无法预知单次调用的最终费用，超额回执会隔离，未知用量暂停后续调用 |
| `WAIT_HUMAN` | 检查 `stop_reasons`。可能有未完成的动作、审查对象过期、工具故障、反复停滞或退修额度耗尽 |
| `WAIT_REVIEW` | 内部循环已停止，需独立核验。查看 `automation.completed` 和各版本材料 |
| `BUDGET`、`CANCELLED` | 不能通过重复启动同名任务刷新预算或撤销取消 |

在 `--batch` 暂停或程序退出后，以下命令从同一账本继续。自定义模型或程序时同时传入原后端选项。不要重复提交草稿。

```powershell
python -B tools/aris_math.py --root "studies" --run night --brief auto --interval 15 --detach
```

机器重启后可由操作系统的任务调度器调用上述续跑命令。程序不会安装常驻服务。回执已写入 `ready.json` 时，程序会按动作 ID 和输入摘要自动对账。若仅有未知状态的派发，先找回原回复。仅当确认原进程已退出且无可用结果时，按 [停止和恢复](MATH_LOOP.md) 用 `reconcile` 关闭这次动作。修复卡住时可用 `reopen` 给出新方向后运行 `auto`。主动终止正在运行的任务时执行以下命令。已发出的外部调用可能仍产生费用，迟到结果会被隔离。

```powershell
python -B tools/aris_math.py --root "studies" --run night --brief cancel --event stop-1
```

## 查阅结果

打开研究项目下的 `.aris/runs/<run>.math/`。暂停、终止或显式执行 `export` 时更新。

| 文件 | 内容 |
|---|---|
| `research.md` | 逐步证明、错误位置、修订、审查项、方向及评分 |
| `candidates/<step>.json` | 每个内部复核通过的版本均有独立冻结的审查目标、证明或反例及内部意见。包含原问题和后续问题 |
| `handoff.json` | 全部事件、原始回执、版本化依赖图和当前审查目标 |
| `status.md` | 最近五步和停止原因 |

自动审查逐项核对定义域、量词次序、假设、推理和极限操作。包含缺口的 PASS、漏项、格式错误和无效工具调用均不能通过。自然语言推理仍有误判可能。所有自动结果保留 `proof_verdict=null`。正式复用必须通过现有的 [proof-checker 和 Wiki 回执流程](MATH_REUSE.md)。已进入后续问题时，原题的 `audit_target` 仍在对应的候选文件中。审查时从 `handoff.json` 取齐相关引理与原件。

## 接入其他执行器

`--worker-command` 和 `--review-command` 接收用户明确提供的 JSON 参数数组。可执行程序应使用绝对路径或 PATH 中的名称。脚本和数据使用绝对路径，因为工作目录是临时目录。每个动作启动新进程。只使用可信程序，命令行中不要放密钥。省略独立审查命令时再次调用同一执行器。

```powershell
python -B tools/aris_math.py --root "studies" --run custom auto --question-file question.md --worker-command '["python","C:/workers/solver.py"]' --review-command '["python","C:/workers/critic.py"]'
```

程序从标准输入读取单个 UTF-8 JSON 对象，包含 `instructions` 与 `task`，通过标准输出返回一个 JSON 回执正文，退出码 0。动作绑定由调度器完成。自定义程序暂不计量 token，启用 token 硬限时会暂停。研究动作使用 [通用回执](MATH_LOOP.md) 的 `reply` 对象。额外的几种回执示例如下。

```json
{"type":"review","verdict":"REVISE","detail":"缺少一致性论证","checks":{"domain":"ok","quantifiers":"gap","assumptions":"ok","argument":"gap","limits":"ok"},"issues":["证明 N 可取成与 x 无关"]}
```

```json
{"type":"directions","detail":"研究必要条件","options":[{"statement":"连续性条件可否弱化为上半连续？","value":4,"feasibility":3,"rationale":"用尖峰列先检验必要性"}]}
```

```json
{"type":"probe","tool":"numeric","action":"counterexample_search","params":{"variables":{"x":[0,1]},"claim":{"lhs":"x*(1-x)","op":"<=","rhs":"0.24"},"samples":80}}
```

自动探针仅允许注册的 SymPy 和数值动作。模型不能指定脚本、Lean 源文件或可执行文件。需要 Lean 时，使用 [单独授权的本地探针](MATH_PROBE_PROTOCOL.md)。对数值反例会先派发精确复核，对未决定义域和振荡极限会记录证明缺口。
