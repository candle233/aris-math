# ARIS Workflow M (RSI) 实验与优化计划（冻结基线版）

> **状态**：在任何 `work/aris/` 源码修改前冻结。本计划约束后续最多 3 轮候选实验（R1–R3）的指标、任务族、同等预算、停止条件与回滚目标。  
> **边界声明**：本计划仅针对隔离副本 `work/aris/` 与公开/合成数据；不触碰只读目录 `aris/`、`math/`、`handoff/`，不改动外部真实 `Stable` 或主仓库 `c:\Users\Mechrevo\aris`，不声称存在独立保留集或真实跨模型家族放行。

---

## 1. 源版本、环境与可核验边界

### 1.1 源版本与校验基线
- **快照来源**：`candle233/aris-math` 提交 `dd23f0aa5f9af8d2c32b2a8d5e664201bacd6bec`（`ARIS-RSI-Antigravity/aris/`，共 390 个文件）。
- **数学原型**：`ARIS-RSI-Antigravity/math/`（122 个文件，`handoff/sources.json` SHA-256 锁定）。
- **开发副本**：`work/aris/`（由 `python3 handoff/run.py prepare` 创建）。
- **对照基线结果**：
  - 制包 Linux 基线 (`handoff/baseline.json`)：5 项套件通过（`trigger` 19、`guard` 4、`provenance` 17、`inventory` ok、`math_quick` 53 pass / 7 skip），12 项公开探针中 7 项通过、5 项失败（`skill_fail`、`mcp_fail`、`global_minimization`、`five_failures`、`sample_inventory`）。
  - 本机 Windows 基线 (`out/baseline-001.json`)：上述 4 项 `aris` 套件及 12 项公开探针结果与 `handoff/baseline.json` **完全一致**（5 项 Workflow M 失败、7 项通过）。另观测到一项 Windows 宿主环境差异：`handoff/run.py` 的 `clean_env()` 移除了 `SYSTEMROOT` 且 `probes.py` 将 `math_quick` 的 `PATH` 置空为无效目录，导致 Python 3.13 在 Windows 下导入 `unittest.mock -> asyncio -> _overlapped` 触发 `OSError: [WinError 10106]`；在保留 `SYSTEMROOT` 且继续隐藏 `lean` 的独立复测中，`math` 快速测试 60 项全部按预期执行（53 通过、7 跳过，退出码 0）。因 `handoff/` 为只读锁定文件，不修改 `run.py`/`probes.py`，后续每次候选验证同时报告 `handoff/run.py candidate` 原始输出与保留 `SYSTEMROOT` 的 `math` 快速验证结果。
  - `handoff/replay.py`：14/14 公开金融与优化 CLI 样例全部匹配（6 条退出 0、6 条退出 1、2 条退出 2）。

### 1.2 主机环境与可用工具
- **操作系统**：Windows（PowerShell 5.1；WSL 未安装 Linux 发行版）。
- **Python**：`3.13.9`（`C:\Users\Mechrevo\anaconda3\python3.exe`）。
- **Shell 与 Git**：Git `2.50.1.windows.1`，Git Bash (`C:\Program Files\Git\bin\bash.exe`) 提供 `bash`、`awk`、`sed`、`date`；**缺少** `jq` 与 `flock`（因此 `tools/meta_opt/` 必须使用 Python 3 标准库实现 JSON 解析与跨平台文件锁，不依赖 `jq`/`flock`）。
- **Lean / Mathlib 状态**：本机 `~/.elan/toolchains/` 仅安装 `leanprover/lean4:v4.37.1`，缺少 `math/lean-toolchain` 与 `math/mathlib-env/sources.json` 锁定的 `leanprover/lean4:v4.19.0`（commit `6caaee842e9495688c1567e78c0e68dbb96942aa`）及 `Mathlib v4.19.0` 缓存（`ARIS_MATHLIB` 未设置，`math/mathlib-env/.lake` 不存在）。遵守离线不安装依赖约束，完整 Lean 复验记录为 `NOT_RUN (missing pinned Lean 4.19.0 & Mathlib v4.19.0)`，绝不把随包 `handoff/math-full.log` 冒充候选运行证据。

### 1.3 不能核验的事实（明确标缺口）
1. **Claude Code 真实 Hook 宿主**：当前宿主无法原生触发 Claude Code 的 `PreToolUse`/`PostToolUse`/`PostToolUseFailure`/`SessionStart`/`SessionEnd` 生命周期；本轮通过本地 stdin/JSONL 重放适配器与 `bash tools/meta_opt/*.sh` 验证完全相同的输入载荷，并在报告中标明本地重放边界。
2. **真实模型触发探针**：按约束不调用 `claude -p` 或付费 API；`trigger_eval.py` 仅做离线解析、分类、统计、错误/未命中分离、误触/无触发对照与命令行回归。
3. **真实跨模型家族评审与独立保留集**：本轮不进行真实外部评审调用（仅实现并验证独立评审接口、同家族/未知家族拒绝、新鲜度校验与模拟替身隔离），亦无作者不可见的独立保留集。
4. **线上 `Stable` 状态**：随包快照仅是 `Baseline` 参考，不代表用户真实安装状态。
5. **模型 Token / API 费用**：离线确定性回放无模型 token 消耗，相关成本栏记录 `N/A (offline deterministic)`，以实测执行时间、工具调用次数与 I/O 字节数替代。

### 1.4 快照与主仓库路径映射及移植风险
对 `ARIS-RSI-Antigravity/aris/`（390 文件）与主仓库 `c:\Users\Mechrevo\aris/`（当前 `HEAD = dd23f0aa5f9af8d2c32b2a8d5e664201bacd6bec`）逐文件做 SHA-256 核对：
- **映射关系**：390/390 个快照文件在主仓库中路径 1:1 一致、字节完全相同（0 缺失、0 内容差异）。
- **主仓库独有内容**：`.git/`、`.github/`、`aris-monitor/`、`assets/`、`community_papers/`、`CHANGELOG*.md`、`CONTRIBUTING.md`、`SETUP_GUIDE.md`、额外 90+ 单元测试与外部桥接器等。
- **移植风险与约束**：
  1. 绝不用 `work/aris/` 覆盖主仓库；仅通过 `out/candidate-*.patch` 按路径审阅后 `git apply` 移植。
  2. 保持 `tools/check_skills_inventory.py` 所有不变量（主线 57 个技能与 `skills/skills-codex/` 一一对应、Codex 镜像禁用字符串检查、README 计数与锚点不变）。
  3. Shell 脚本（`log_event.sh`、`check_ready.sh`）强制保留 LF 换行符（防止 Windows CRLF 破坏 Linux/macOS Bash）。
  4. 新增测试放在 `work/aris/tests/` 独立文件中，不依赖修改 `handoff/run.py` 固定复用的 3 个原版测试文件（`test_trigger_eval.py`、`test_corpus_write_guard.py`、`test_provenance.py`），同时保证新增功能对这 3 个固定原版测试 100% 向后兼容。

---

## 2. 冻结指标体系

### 2.1 主要指标（按三关分别记账，禁止混算）

| 关卡 | 指标名 | 定义 / 分母 | 目标 / 硬门槛 |
|---|---|---|---|
| **第一关：数据质量** | 公开探针通过率 | `handoff/run.py` 12 项公开探针 | `12/12` 通过（消除全部 5 项基线 Workflow M 缺口） |
| **第一关：数据质量** | 原版固定测试兼容 | `trigger`、`guard`、`provenance`、`inventory` + 独立 `math_quick`（保留 `SYSTEMROOT`） | 100% 通过无退化 |
| **第一关：数据质量** | 新增边界回归通过率 | 重复投递、同秒事件、并发、截断行、空文件、旧游标、日志轮换、全局泄露审计、触发样例（中英改写/近义误触/无触发/探针错与未命中分离） | 每项均展示「旧版失败 → 新版通过」对照，新版 100% 通过 |
| **第二关：数学 RSI** | **严重误放率（硬阻断）** | 错误样本被误放数 / 错误样本数（按 F1–F3, O1–O3, X, D, L 分题族） | **`0 / N`**；任意 1 例严重误放立即阻断晋升 |
| **第二关：数学 RSI** | 正确样本误拦率 | 正确样本被误拦数 / 正确样本数（按题族） | 严格低于朴素对照（目标 `0 / N`） |
| **第二关：数学 RSI** | 跨假设误迁移率 | 反向假设变体错误套用旧结论数 / 反向假设变体数 | **`0 / N`**（跨信息集/假设/版本强制失效重验） |
| **第二关：数学 RSI** | 重复错误率（配对消融） | Round 2 重复犯 Round 1 同类错误数 / 适用变体数 | 候选版（开记忆） < 候选版（关记忆消融） 且 < 朴素策略；原版无此能力标 `UNSUPPORTED` |
| **第二关：数学 RSI** | 待复核率 & 有效结论覆盖率 | 待复核数 / 组样本数；有效结构化判定数 / 组样本数 | 禁止靠全部拒绝/全部待复核刷低误放率；有效覆盖率明确高于 0 并保留未知/冲突状态 |
| **第二关：数学 RSI** | 工具故障与负向结论分离率 | 正确区分 `tool_fault` / `input_error` / `negative_finding` / `check_completed` / `insufficient_evidence` | 100%（含超时、畸形输出、未知工具变体） |
| **第三关：治理回滚** | 公开治理向量通过率 | `handoff/governance-cases.jsonl` 11 项（A27、A28a、A28b、A29、A30、G1–G6） | `11/11` 通过，并校验真实磁盘状态、拒绝日志、备份与恢复闭包 |

### 2.2 次要指标（仅在主要质量门槛满足后启用）
- **效率基准（R3）**：针对明确可测量的瓶颈——`check_ready.sh` / 事件日志增量游标统计（含字节偏移+inode/首行指纹校验以处理轮换与补写）及按逻辑依赖闭包提取最小上下文（相对全量读取）。
  - **等价性先验**：增量结果必须与全量扫描 100% 逐字段等价（覆盖追加、同秒、重复、损坏行、日志轮换、截断补写）。
  - **实测指标**：同机交替运行，分别报告冷启动耗时、稳态耗时、中位数（ms）、读取字节数（bytes）、峰值 Python 内存（`tracemalloc` KiB）。
  - **采纳门槛**：输出完全等价且稳态中位数耗时或读取字节数改善 ≥ 15%；若无明确收益则回滚复杂化并记入失败实验账本。

---

## 3. 任务族、重复次数与同等预算

### 3.1 任务族清单
1. **H 族（Hook 与日志质量）**：12 项公开探针 + 14 项新增边界与兼容性场景（重复投递、同秒多条、多线程/多进程并发、截断行、空文件、损坏 JSONL、旧版无 `outcome` 日志、旧秒级游标、日志轮换、全局隐私审计、双宿主入口重放）。
2. **T 族（触发评测与样例集）**：替换失效 `check-gpu`，保留 ≥5 技能、≥15 查询，扩充中英文意图改写、相近技能易混淆对照、不应触发的负向对照，以及全错/部分错/无效样本的报告区分。
3. **M 族（数学研究公开案例，14 题 + 扩展变体）**：
   - 金融：`F1` 持仓可测性 (`f0`/`f1`)、`F2` 均衡 (`market`/`market-wrong`)、`F3` 经验时间线泄漏 (`events`/`events-leak`)。
   - 优化：`O1` KKT 最优性 (`interior`/`nonoptimal`)、`O2` 对偶证书与原解最优性分离 (`interior`/`wrong-price`)、`O3` 参数敏感性与折点不可微 (`interior`/`kink`)。
   - 无效输入与故障变体：`X1`/`X2`（模型不匹配退出 2）+ 新增合成故障变体（超时、非 JSON 畸形输出、未知工具退出 1）。
   - 配对两轮变体：围绕 F1（信息集变更、等价改写、仓位/费用假设变更）、F3（时间线合法改写 vs 泄漏变体）、O2（对偶乘子错 vs 原变量非最优）、O3（光滑区改写 vs 折点）构造 Round 1 经验记录与 Round 2 检索对照（含开记忆、关记忆消融、人为构造的朴素退出码策略对照）。
4. **D 族（版本沿革、逻辑依赖与布尔推理）**：基于 `math/demo.jsonl`（`OPT@1`、`T@1`、`T@2`、`L1@1`、`C@1`、`LOG@1`/`Z@1`）核验 `derived_from` 与 `uses`/`needs` 分离、修改 `L1@1` 仅影响 `["C@1", "T@2"]`、单条路线被证伪不等于目标被证伪、NOT/XOR/parity vs exactly_one/冲突/未知态。
5. **L 族（形式化范围与回执新鲜度）**：对照 `math/test_lean.py` 核验过期回执、篡改命题/假设/证明哈希、作用域错配（如 `t1` 回执用于 `T@2`、`f0` 与 `f1` 互换、有限维 KKT 不可替代无限维可微性）、工具缺失（`UNAVAILABLE`）与正确匹配（`RECORDED_KERNEL_CHECK` 且 `proof_verdict=None`）。
6. **G 族（治理与回滚演练）**：`handoff/governance-cases.jsonl` 全部 11 项公开向量（A27、A28a、A28b、A29、A30、G1–G6），在隔离临时目录执行真实文件写入/拒绝/备份/恢复与受影响依赖闭包复查。

### 3.2 重复次数与同等预算
- **确定性正确性测试**：每题在固定种子与相同输入下配对执行（1 次确定性运行 + 并发/竞态测试 8 进程 × 10 事件重复验证稳定性）。
- **两轮研究配对对照**：同一批 Round 2 变体在完全相同输入、相同底层数学 CLI 工具预算（每题最多调用 1 次外部数学检查器，除非命中前置守卫拦截并记录实际调用次数）与相同离线环境下，分别跑：
  1. 原版（记 `UNSUPPORTED`，无条件化经验检索）；
  2. 人为构造的朴素策略对照（显式标记为 `synthetic_naive_nonzero_is_fault`，**不归因于原版**）；
  3. 候选版（关闭经验检索消融，`memory_enabled=False`）；
  4. 候选版（启用条件化经验检索，`memory_enabled=True`）。
- **效率基准重复次数**：在 5,000 行与 20,000 行合成日志上各做 3 次冷启动 + 15 对稳态交替测量（Full vs Incremental，交替顺序消除系统抖动），报告冷启动、稳态均值、中位数、P95、读取字节数与内存峰值。
- **候选实验轮次预算**：最多 **3 轮**（R1、R2、R3），每轮单独记录输入、假设、改动、命令、指标、失败项与决策。

---

## 4. 停止条件与回滚目标

### 4.1 停止条件
1. **硬阻断停止（立即 REJECT 当前改动并回滚）**：
   - 出现任意 1 例严重误放（如允许时间线泄漏、错放不可行策略、过期/篡改 Lean 回执升格为证明）；
   - 任何治理测试中出现自批、越权修改阈值/保留题答案、未授权改动 Stable、伪造正式审批凭据；
   - 任一原版固定测试（`trigger`、`guard`、`provenance`、`inventory`）回归失败。
2. **质量收敛进入效率阶段**：R1 与 R2 完成后，全部 12 项公开探针、全部数据质量边界测试、两轮数学 RSI 配对实验及 11 项治理向量全部通过，才启动 R3 效率实验。
3. **效率实验停止/撤销条件**：若 R3 无法通过 100% 输出等价检验，或稳态中位数耗时与读取字节数均无 ≥ 15% 的可测改善，立即撤销 R3 复杂化改动并保留失败记录。
4. **最终交付判定约束**：最终报告建议只能取 `REJECT`、`INCONCLUSIVE` 或 `REVIEW_REQUIRED`；因缺少独立保留集、真实跨家族模型复审与人工批准，**禁止**输出已升级或生产可用结论。

### 4.2 回滚目标
- **代码补丁回滚**：`ARIS-RSI-Antigravity/aris/`（只读基线 `dd23f0aa5f9af8d2c32b2a8d5e664201bacd6bec`）。验证方法：通过 `python3 handoff/run.py export` 在干净临时副本上验证 `git apply` 正向一致，并另做 `git apply -R` 反向回滚验证恢复到基线 SHA-256。
- **运行时模拟升级回滚（A29 / G6）**：隔离临时环境内从 `sandbox-v2` 原子恢复至 `sandbox-v1` 备份与可读索引，保留全部失败审计轨迹，并只对 `L1@1` 变更的受影响闭包 `["C@1", "T@2"]` 触发复查。
