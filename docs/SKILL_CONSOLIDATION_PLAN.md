# ARIS-Math 技能语料库第二轮收敛方案（59 → 30）

> **状态**：**Wave 1 已落地执行（59 → 47，净减 12 个文献检索技能）**；Wave 2–3（47 → 30）待人工确认后按波次继续落地（遵循 `tools/meta_opt/skill_hygiene.py` 治理约束：任何技能合并、降级或退场必须经人工审核与 `/meta-apply` / 分波次 PR 执行，不自动篡改技能库）。
>
> **审计驱动工具**：
> - `python tools/meta_opt/skill_hygiene.py prune --skills-dir skills`（已升级支持语义族类重叠与薄包装技能检测；Wave 1 落地后在 47 个技能上仍检出 6 个待收敛能力族、12 个族内候选）
> - `python tools/sync_codex_skills.py check`（审计 `skills/` 与 `skills/skills-codex/` 漂移；已修复 `render-html` 2 处脚本/模板漂移，剩余 4 处为 Codex 措辞定制）

---

## 一、收敛目标与原则

当前 `math` 分支已将技能从 85 减至 59，但仍存在明显的“半裁剪”与职责碎片化：

1. **文献/搜索入口过度碎片化**：`lit-search` 组单独占了 **13 个技能**（22% 的全库体量），但没有任何技能强依赖除 `research-lit` 外的子搜索技能。
2. **工作流与子步骤双轨并存**：`paper-writing` 与 `paper-write`/`paper-plan`、`auto-review-loop` 与 `auto-review-loop-llm`、`paper-talk` 与 `paper-slides`/`slides-polish`、`experiment-bridge` 与 `run-experiment`/`monitor-experiment`/`analyze-results`、`research-refine` 与 `research-refine-pipeline`、`research-wiki` 与 `wiki-enrich` 长期维护多份相似流程。
3. **非数学向与薄脚本技能残留**：`research-implement-feature`（通用软件工程建特性）、`render-html`（确定性 Python 渲染脚本，被 8 个技能当作工具调用，适合下沉为共享工具而非独立 Slash Skill）。
4. **安全门禁零削弱**：14 个 `PROTECTED_SKILLS` 中的核心防线全部保留能力（其中 13 个保持独立技能；`citation-crosscheck` 可选并入 `citation-audit --double-blind` 并原样保留 `cx_verify.py` 确定性门禁，或保持独立使总数为 31）。

### 收敛后总览（59 → 30，净减 29 个 / -49.2%）

| 处置类别 | 数量 | 说明 |
|---|---:|---|
| **KEEP（保留独立技能）** | **30** | 职责正交、覆盖完整数学研究与投稿闭环的核心技能 |
| **DEMOTE_TO_REFERENCE（降级为 `references/*.md` + 现有脚本/MCP）** | **14** | 12 个细分搜索源 + `analyze-results` + `mermaid-diagram`（底层 `tools/*.py` 和 MCP Server 全部保留！） |
| **MERGE（合并入父工作流子模式）** | **13** | 合并重叠流程与薄包装，全部在 `tools/retired-skills.tsv` 登记确定性迁移目标 |
| **DEMOTE_TO_TOOL（下沉为共享确定性工具）** | **1** | `render-html` → `tools/render_html.py` + `shared-references/render-html.md` |
| **RETIRE（退出 `math` 分支）** | **1** | `research-implement-feature`（归档退出数学分支，保留在通用分支） |
| **合计** | **59** | **100% 覆盖当前 `skills/` 全部 59 个技能** |

> **可选微调（30 ↔ 32）**：
> - 若高频单独调用 `/arxiv` 或 `/sci-bot`，可将其留在 KEEP（总数 31–32）。
> - 若希望 `citation-crosscheck` 作为独立受保护技能不参与合并，可将其保留为 KEEP（总数 31）。

---

## 二、59 个技能逐项处置清单

> 保护标记：`[P]` 表示位于 `tools/meta_opt/skill_hygiene.py` 的 `PROTECTED_SKILLS`（共 14 个）。行数来自当前 `skills/<name>/SKILL.md` 实测。

### 1. `lit-search`（13 → 1，净减 12）

| # | 技能 | 行数 | 当前配置 | 处置 | 迁移目标 / 保留方式 | 理由 |
|---:|---|---:|---|---|---|---|
| 1 | `research-lit` | 791L | core / implicit | **KEEP** | 统一文献与检索路由入口 | `idea-discovery` 唯一硬依赖的检索技能；已内置多源路由与去重 |
| 2 | `arxiv` | 248L | core / implicit | **DEMOTE_TO_REFERENCE** | `research-lit/references/sources-arxiv.md` + 保留 `tools/arxiv_fetch.py` | 纯数据源适配，无任何 `requires` 依赖 |
| 3 | `alphaxiv` | 196L | optional / implicit | **DEMOTE_TO_REFERENCE** | `research-lit/references/sources-alphaxiv.md` | 单篇速读规则，适合按需加载 |
| 4 | `deepxiv` | 270L | optional / implicit | **DEMOTE_TO_REFERENCE** | `research-lit/references/sources-deepxiv.md` + 保留 `tools/deepxiv_fetch.py` | SDK 包装，适合参考文档 + 脚本 |
| 5 | `semantic-scholar` | 236L | optional / implicit | **DEMOTE_TO_REFERENCE** | `research-lit/references/sources-s2.md` | API 查询规范，无独立多阶段状态机 |
| 6 | `openalex` | 233L | optional / implicit | **DEMOTE_TO_REFERENCE** | `research-lit/references/sources-openalex.md` + 保留 `tools/openalex_fetch.py` | API 封装脚本已有，无需单独占 Skill 槽位 |
| 7 | `sci-bot` | 154L | core / implicit | **DEMOTE_TO_REFERENCE** | `research-lit/references/sources-sci-bot.md` + 保留 `sci-bot` MCP Server | MCP 工具自身已提供 schema，只需路由规则说明（高频使用可按需单留） |
| 8 | `agent-reach` | 123L | core / implicit | **DEMOTE_TO_REFERENCE** | `research-lit/references/sources-agent-reach.md` | 多平台只读工具说明，属于参考/MCP 配置 |
| 9 | `exa-search` | 205L | optional / implicit | **DEMOTE_TO_REFERENCE** | `research-lit/references/sources-web.md` + 保留 `tools/exa_search.py` | 5 个网页搜索源合并为统一路由表 |
| 10 | `keenable-search` | 151L | optional / implicit | **DEMOTE_TO_REFERENCE** | `research-lit/references/sources-web.md` + 保留 `tools/keenable_search.py` | 同上 |
| 11 | `firecrawl-search` | 218L | optional / implicit | **DEMOTE_TO_REFERENCE** | `research-lit/references/sources-web.md` + 保留 `tools/firecrawl_search.py` | 同上 |
| 12 | `webrouter-search` | 77L | optional / explicit | **DEMOTE_TO_REFERENCE** | `research-lit/references/sources-web.md` + 保留 `tools/webrouter_search.py` | 仅 77 行薄封装 |
| 13 | `web-debug-search` | 334L | optional / implicit | **DEMOTE_TO_REFERENCE** | `research-lit/references/sources-web-debug.md` + 保留 `tools/web_debug_search.py` | 调试搜索属于开发辅助参考，不进入论文引用链 |

### 2. `ideation`（8 → 5，净减 3）

| # | 技能 | 行数 | 当前配置 | 处置 | 迁移目标 / 保留方式 | 理由 |
|---:|---|---:|---|---|---|---|
| 14 | `idea-discovery` | 547L | core / implicit | **KEEP** | W1 选题发现主流程（吸收 `idea-creator` 为 `--mode brainstorm`） | 已有完整多阶段编排；合并后减少重叠 |
| 15 | `idea-creator` | 620L | core / implicit | **MERGE** | 并入 `idea-discovery`（`--brainstorm-only` + `references/brainstorm.md`） | 仅作为 W1 的第一阶段被 `idea-discovery` 硬依赖 |
| 16 | `novelty-check` | 156L | core / implicit | **KEEP** | 独立查新与最近先验对照 | 高频单点调用（写论文/立项前独立查新） |
| 17 | `research-refine` | 783L | core / implicit | **KEEP** | 问题锚定与方法打磨（吸收 `research-refine-pipeline` 的 `--with-plan`） | 核心理论方案打磨入口 |
| 18 | `research-refine-pipeline` | 198L | core / implicit | **MERGE** | 并入 `research-refine`（`--with-plan` 串联 `experiment-plan`） | 典型 2-skill 薄包装，无独立核心逻辑 |
| 19 | `research-wiki` `[P]` | 513L | core / implicit | **KEEP** | 持久化研究知识图谱与命题账本（吸收 `wiki-enrich` 为 `enrich` 模式） | 核心记忆底座，受保护 |
| 20 | `wiki-enrich` | 258L | core / explicit | **MERGE** | 并入 `research-wiki`（`enrich` 子命令/模式） | 已硬依赖 `research-wiki` 且为 explicit-only |
| 21 | `research-pipeline` | 481L | core / implicit | **KEEP** | 端到端顶层编排（W1 → W1.5 → W2 → W3） | 全自动无人值守主入口 |

### 3. `review-loop`（4 → 3，净减 1）

| # | 技能 | 行数 | 当前配置 | 处置 | 迁移目标 / 保留方式 | 理由 |
|---:|---|---:|---|---|---|---|
| 22 | `research-review` | 214L | core / implicit | **KEEP** | 单轮深度批判性审稿 | 与多轮闭环有明确使用场景区分（被 `idea-discovery` 直接依赖） |
| 23 | `auto-review-loop` | 1119L | core / implicit | **KEEP** | W2 多轮 review → fix → re-review 闭环（统一支持所有 reviewer 后端） | 已有 `reviewer-backends.md` 路由机制 |
| 24 | `auto-review-loop-llm` | 288L | optional / explicit | **MERGE** | 并入 `auto-review-loop`（`--reviewer llm-chat` + `references/llm-chat-backend.md`） | 消除同构循环的双份维护 |
| 25 | `kill-argument` `[P]` | 461L | core / implicit | **KEEP** | 双线程对抗性拒稿论证与逐点辩护 | 核心投稿前压力测试，受保护 |

### 4. `theory`（7 → 5，净减 2）

| # | 技能 | 行数 | 当前配置 | 处置 | 迁移目标 / 保留方式 | 理由 |
|---:|---|---:|---|---|---|---|
| 26 | `aris-analysis` `[P]` | 64L | optional / implicit | **KEEP** | 数学分析日常推导、反例压测、`--math-loop` 驱动与通用探针入口 | 核心数学工作台，受保护（建议同步升级为 `core` profile） |
| 27 | `proof-writer` | 236L | optional / implicit | **KEEP** | 论文级正式证明撰写与推导整理（吸收 `formula-derivation` 理论线整理模式） | 与 `aris-analysis`（探索/反例）和 `proof-checker`（审计）形成清晰三角 |
| 28 | `proof-checker` `[P]` | 957L | core / implicit | **KEEP** | 严格证明审计、投稿门禁、`PROOF_AUDIT.json` 与 Wiki 命题登记 | 核心审计门禁，受保护 |
| 29 | `lean-formalize` `[P]` | 388L | optional / implicit | **KEEP** | 外层研究级形式化统筹（语义对齐 A/B/C、义务账本、公理审计） | 外层语义对齐角色不可替代，受保护 |
| 30 | `lean4` `[P]` | 249L | optional / implicit | **KEEP** | 内层战术级 Lean 4 LSP 引擎 + 4 个证明子代理 | 内层类型检查角色不可替代，受保护（后续按需瘦身超长 reference） |
| 31 | `formula-derivation` | 279L | optional / implicit | **MERGE** | 并入 `proof-writer`（`--mode derivation` + `references/formula-derivation.md`） | 与 `aris-analysis` / `proof-writer` 职责重叠，无 `requires` 依赖 |
| 32 | `proof-orchestrator` | 263L | optional / explicit | **MERGE** | 并入 `aris-analysis`（`references/manual-handoff.md`） | 已有 `math_loop` 状态机替代编排；仅保留人工 GPT Pro 交接模板 |

### 5. `experiments`（8 → 4，净减 4）

| # | 技能 | 行数 | 当前配置 | 处置 | 迁移目标 / 保留方式 | 理由 |
|---:|---|---:|---|---|---|---|
| 33 | `experiment-plan` | 251L | core / implicit | **KEEP** | Claim 驱动的数值验证/实验路线图 | 理论论文的数值验证与 ML 理论实验均需独立规划 |
| 34 | `experiment-bridge` | 399L | core / implicit | **KEEP** | W1.5 实验实现、部署运行与监控统一入口（吸收 `run-experiment`、`monitor-experiment`） | 收口实验执行生命周期 |
| 35 | `run-experiment` | 340L | core / implicit | **MERGE** | 并入 `experiment-bridge`（`--mode run` + `references/deploy-backends.md`） | 减少部署与桥接割裂 |
| 36 | `monitor-experiment` | 140L | core / implicit | **MERGE** | 并入 `experiment-bridge`（`--mode monitor`） | 140 行监控子步骤无需独立占槽位 |
| 37 | `analyze-results` | 40L | core / implicit | **DEMOTE_TO_REFERENCE** | `result-to-claim/references/statistical-analysis.md` | 仅 40 行，几乎是纯统计规范清单 |
| 38 | `experiment-audit` `[P]` | 309L | core / implicit | **KEEP** | 实验诚实度交叉审计 | 核心诚信防线，受保护 |
| 39 | `result-to-claim` `[P]` | 342L | core / implicit | **KEEP** | 实验结果到命题支撑度的裁决门禁 | 核心裁决门禁，受保护 |
| 40 | `research-implement-feature` | 595L | optional / explicit | **RETIRE** | 从 `math` 分支退出（保留于通用/CS 分支） | 偏通用工程功能开发，与数学研究分支目标偏离 |

### 6. `paper-core`（11 → 7，净减 4）

| # | 技能 | 行数 | 当前配置 | 处置 | 迁移目标 / 保留方式 | 理由 |
|---:|---|---:|---|---|---|---|
| 41 | `paper-writing` | 947L | core / implicit | **KEEP** | W3 论文规划与逐节 LaTeX 撰写统一入口（吸收 `paper-plan`、`paper-write` 为 `--phase plan\|write`） | 消除 `paper-write` / `paper-writing` 最明显的命名与职责混淆 |
| 42 | `paper-plan` | 400L | core / implicit | **MERGE** | 并入 `paper-writing`（`--phase plan` + `references/paper-plan.md`） | 大纲是写作前置阶段，统一归口减少跳转 |
| 43 | `paper-write` | 698L | core / implicit | **MERGE** | 并入 `paper-writing`（`--phase write` + `references/section-drafting.md`） | 审计报告明确指出的核心重叠项 |
| 44 | `paper-compile` | 267L | core / implicit | **KEEP** | LaTeX 编译修错与投稿格式体检 | 被 `paper-writing` 与 `resubmit-pipeline` 共用，高频独立调用 |
| 45 | `paper-figure` | 340L | core / implicit | **KEEP** | 出版级图表与表格生成（吸收 `mermaid-diagram`） | 统一论文可视化资产生成 |
| 46 | `auto-paper-improvement-loop` | 713L | core / implicit | **KEEP** | 2 轮盲审润色与重编译闭环 | 被 `paper-writing` 与 `resubmit-pipeline` 硬依赖 |
| 47 | `paper-claim-audit` `[P]` | 367L | core / implicit | **KEEP** | 零上下文论文数字/结论核对 | 核心审计门禁，受保护 |
| 48 | `citation-audit` `[P]` | 561L | core / implicit | **KEEP** | 引用存在性与语境核查（吸收 `citation-crosscheck` 为 `--double-blind` 模式，保留 `cx_verify.py`） | 两个引用审计收口为一个，安全门禁强度不降反升 |
| 49 | `citation-crosscheck` `[P]` | 532L | core / explicit | **MERGE** | 并入 `citation-audit`（`--double-blind` + `scripts/cx_verify.py`） | 与 `citation-audit` 同属引用核验（若需严格保留全部 14 个独立 `[P]`，可保留为第 31 个技能） |
| 50 | `integrity-forensics` `[P]` | 284L | core / implicit | **KEEP** | 投稿前诚信取证扫描 | 核心审计门禁，受保护 |
| 51 | `render-html` | 327L | core / implicit | **DEMOTE_TO_TOOL** | 下沉为 `tools/render_html.py` + `skills/shared-references/render-html.md` | 本质是确定性渲染工具脚本，被 8 个技能按脚本调用，无需占 Slash Skill 槽位 |

### 7. `paper-visuals`（4 → 1，净减 3）

| # | 技能 | 行数 | 当前配置 | 处置 | 迁移目标 / 保留方式 | 理由 |
|---:|---|---:|---|---|---|---|
| 52 | `mermaid-diagram` | 345L | optional / implicit | **DEMOTE_TO_REFERENCE** | `paper-figure/references/mermaid-diagram.md` | 示意图语法规范，无需独立技能 |
| 53 | `paper-talk` | 392L | optional / implicit | **KEEP** | W6 学术演讲与幻灯统一入口（吸收 `paper-slides`、`slides-polish`） | 统一幻灯制作与逐页打磨 |
| 54 | `paper-slides` | 627L | optional / implicit | **MERGE** | 并入 `paper-talk`（`--slides-only` + `references/beamer-pptx.md`） | 消除 `paper-talk` / `paper-slides` 入口混淆 |
| 55 | `slides-polish` | 580L | optional / implicit | **MERGE** | 并入 `paper-talk`（`--polish-only` + `references/slides-polish.md`） | 仅在 `paper-slides` 之后使用，归入同一生命周期 |

### 8. `submission`（2 → 2，净减 0）

| # | 技能 | 行数 | 当前配置 | 处置 | 迁移目标 / 保留方式 | 理由 |
|---:|---|---:|---|---|---|---|
| 56 | `rebuttal` | 389L | core / implicit | **KEEP** | W4 审稿意见解析与安全回复 | 独立投稿后阶段，边界清晰 |
| 57 | `resubmit-pipeline` | 458L | core / implicit | **KEEP** | W5 零新增实验/零改 bib 的跨会重投闭环 | 强约束专用流程，边界清晰 |

### 9. `meta-utils`（2 → 2，净减 0）

| # | 技能 | 行数 | 当前配置 | 处置 | 迁移目标 / 保留方式 | 理由 |
|---:|---|---:|---|---|---|---|
| 58 | `meta-optimize` `[P]` | 509L | core / implicit | **KEEP** | 只读语料自优化提案生成器 | 只读生产者，受保护 |
| 59 | `meta-apply` `[P]` | 171L | optional / explicit | **KEEP** | 唯一允许修改语料库的受控落地门禁 | 与 `meta-optimize` 维持权限分离，受保护 |

---

## 三、分波次落地路线图与同步检查点

建议按 **3 个低风险波次** 执行，每波次独立验证 `python tools/check_skills_inventory.py`、`python tools/sync_codex_skills.py check` 和全量 `pytest`：

### Wave 1：文献检索收口（59 → 47，-12，零依赖边破坏） — ✅ 已完成
1. 已将 12 个细分检索技能的检索规则无损迁入 `skills/research-lit/references/sources-*.md`（及 `skills/skills-codex/research-lit/references/` 镜像），底层 `tools/*_fetch.py`、`tools/*_search.py` 与 `sci-bot` MCP Server 全部保留。
2. 已在 `tools/retired-skills.tsv` 登记 12 条确定性迁移路由（目标均为 `research-lit`）。
3. 已同步移除 12 个独立技能目录，并更新 `tools/skill-groups.tsv`、`tools/skill-profiles.tsv`、`docs/SKILLS_CATALOG.md`、`README*.md`、`AGENT_GUIDE.md`、`docs/ARIS_INTRO.*`、`skills/skills-codex/README*.md` 及相关测试。

### Wave 2：重叠工作流与薄包装合并（47 → 36，-11）
1. 合并 `auto-review-loop-llm` → `auto-review-loop`、`research-refine-pipeline` → `research-refine`、`wiki-enrich` → `research-wiki`、`formula-derivation` → `proof-writer`、`proof-orchestrator` → `aris-analysis`。
2. 合并 `run-experiment` + `monitor-experiment` → `experiment-bridge`，`analyze-results` → `result-to-claim/references/`，退场 `research-implement-feature`。
3. 合并 `paper-slides` + `slides-polish` → `paper-talk`，`mermaid-diagram` → `paper-figure/references/`。
4. 更新 `idea-discovery`、`research-pipeline`、`experiment-bridge` 中的 `requires` 引用。

### Wave 3：论文主线与工具下沉（36 → 30，-6）
1. 合并 `paper-plan` + `paper-write` → `paper-writing`（保留 `--phase plan|write` 单阶段入口）。
2. 合并 `idea-creator` → `idea-discovery`（保留 `--brainstorm-only` 入口）。
3. 下沉 `render-html` 为 `tools/render_html.py` + `skills/shared-references/render-html.md`（同步消除目前 `skills/render-html` 与 `skills/skills-codex/render-html` 之间的脚本漂移）。
4. （可选，需经 `/meta-apply` 审核）合并 `citation-crosscheck` → `citation-audit --double-blind` 并原样迁移 `cx_verify.py` 门禁。

---

## 四、配套防漂移机制（本轮已落地）

1. **`tools/meta_opt/skill_hygiene.py` 升级**：在保留原有词面 Jaccard + `events.jsonl` 零调用检测的基础上，新增能力族重叠审计（`family_overlap_candidates`）、薄包装审计（`thin_wrapper_candidates`）以及 `invocation_counts` 统计，解决无日志时输出 0 候选的盲区。
2. **`tools/sync_codex_skills.py` 新增**：提供 `check`（一键扫描双份镜像缺失、禁用词、支持脚本/参考文件哈希漂移和章节数漂移）、`sync-assets`（支持文件安全同步，默认 dry-run）和 `scaffold`（机械化生成 Codex 镜像草稿），减少手工维护 `skills/skills-codex/` 的漂移风险。
