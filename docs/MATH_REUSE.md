# 数学命题的版本与复查

接续 W7 时，先用本轮准备引用的原句、假设和版本复查。`check_claim` 读取
`research-wiki/graph/claims.jsonl` 以及引用的原件。索引和查询摘要只有重建时的状态。
下列命令从 ARIS 仓库根目录运行，在项目中也可把脚本路径换成解析到的 `$WIKI_SCRIPT`。

```bash
python tools/research_wiki.py check_claim research-wiki headline@2 \
  --statement "S_h converges uniformly on K" \
  --scope "K compact, fixed parameter family, common modulus"
```

| 退出码 | 如何使用输出 |
|---|---|
| 0 | `reusable=true`。按 `witness` 找到 `routes` 中的路线，沿 `needs` 和 `premises` 核对证据，保存本次报告到新 run |
| 1 | `reusable=false`。检查 `reason`、各路线的 `unresolved` 及 `sources[].error`，处理过期文件、版本、作用域或证明缺口 |
| 2 | 找不到指定版本或输入损坏。先修复记录，禁止根据旧索引采用 |

`history` 保存该版本最近一次登记的状态。`current` 单独给出 `reusable`、`refuted` 或
`review_required`。`sources` 中的 `receipt` 和 `trace` 通常相对 Wiki 目录解析，跨盘符时保留绝对路径。`withdrawn`
保留旧审查指针。一个前提失败只阻断用到它的路线。只有针对该命题的反例原件仍有效，
才会显示当前已证伪。程序核对版本、范围字符串、原件摘要和依赖关系。审查真实性、证明
正确性以及不同表述能否互推仍由研究者核对，`proof_verdict` 始终为空。

## 接入 Math Loop 的单命题审查

录入前先确认本轮已选中完整义务，实际运行 `proof-checker`。只有这个技能负责写入正式审查。
例如运行名为 `lemma-run`，本轮目标为 `T@2`，相应 Wiki 命题为 `estimate@2`。
在项目根目录执行下列操作，`ARIS_REPO` 指向提供工具的仓库。若项目尚未启用 Wiki，
可先用 `python "$ARIS_REPO/tools/research_wiki.py" init research-wiki` 初始化。

1. 读取 `.aris/runs/lemma-run.math/handoff.json`，核对 `audit_target.context`、`goal`
   及所有证据原件。把本次实际送审的推导和原始审稿响应放到新的审查目录。
   `handoff.json` 是每次恢复都会更新的视图。要引用其中的证明内容，先保存不可变副本。
   未取全材料、未确认适用范围、审稿失败或缺席时保留待审。
2. 使用 [proof-checker 的审计格式](../skills/proof-checker/SKILL.md)，在目录中生成单命题
   `PROOF_AUDIT.json`。在 `details.math_loop` 原样放入整个 `audit_target`，
   它包含 `schema_version`、完整的 `context` 与 `goal`、`target_sha256`。
   匹配覆盖上下文 ID、逻辑、显式假设数组、目标版本、原句、作用域、量词、对象域及其余冻结字段。
   `run_id` 和事后关联的 `wiki_goal` 不参与摘要。改动语义应另建版本。
3. `audit_scope.required_inputs` 列出实际覆盖的原件，`exceptions` 为空对象。
   `audited_input_hashes` 按文件记录 `sha256:<十六进制摘要>`。
   `trace_path` 指向原始审稿响应文件或目录，路径相对审查目录解析。
   按实际返回填写 `thread_id`、执行和审稿模型、族别、独立性、审批结果、UTC 时间、
   `details.theorems_audited` 与 `details.issues`。可选 `expires_at` 是含时区的 ISO 时间。
   本协议仅接收完整覆盖一个命题的记录。整篇论文的投稿审计另行保留。
4. 以下仅展示 `details.wiki_claim` 字段的结构。这个自足证明示例假定有真实独立审稿
   原件 `traces/direct.md`，`trace_path` 为 `traces`，且审查已明确接受此精确命题。

```json
{
  "target": "estimate@2",
  "statement": "For every theta, |D S_h(theta)| <= h",
  "scope": "0 < h <= 1, theta in R, S_h(theta) = h^2 sin(theta/h)",
  "status": "verified",
  "routes": [{"name": "explicit", "needs": [], "trace": "traces/direct.md"}]
}
```

命题含依赖时，`needs` 引用同一上下文中已登记并经完整审查的 Wiki 版本。
独立路线分别列出。所有审查都要从新目录登记，保留旧目录以便追溯。

| 实际审查 | Wiki 记录及读取权限 |
|---|---|
| 跨族、已接受、`PASS / all_proofs_complete`，无缺口 | `verified`，当前来源和依赖仍有效才允许复用 |
| 同族临时通过或其他 provisional PASS | `unproven`，以单个 `trace` 字段代替路线，返回 `provisional`，不能覆盖已接受审查 |
| 审查指出缺口，未独立证伪 | `unproven`，同样提供单个 `trace`，返回 `rejected` |
| 独立接受了精确反例，原证明审查为 FAIL | `refuted`，以 `counterexample` 路径代替路线，只影响这个版本 |
| 缺审、来源过期、声明冲突或覆盖不全 | 保留证据并复查，不能批准 |

审查确实满足第一行条件时，由 `proof-checker` 在项目根目录登记，随后研究运行关联版本。
这里的文件路径、目标、原句和作用域都应取自当次记录。

```bash
WIKI_SCRIPT="$ARIS_REPO/tools/research_wiki.py"
MATH_DRIVER="$ARIS_REPO/tools/aris_math.py"
HANDOFF=".aris/runs/lemma-run.math/handoff.json"
python "$WIKI_SCRIPT" add_claim research-wiki --slug estimate --version 2 \
  --name "Derivative bound" --status verified --update-on-exist \
  --statement "For every theta, |D S_h(theta)| <= h" \
  --scope "0 < h <= 1, theta in R, S_h(theta) = h^2 sin(theta/h)" \
  --provenance "prompts/review-02/PROOF_AUDIT.json"
python "$WIKI_SCRIPT" check_claim research-wiki estimate@2 --handoff "$HANDOFF"
python "$MATH_DRIVER" --run lemma-run link --event review-02 --node T@2 --wiki-goal estimate@2
python "$MATH_DRIVER" --run lemma-run status
```

此后每次 `status` 或 `resume` 都重新读取 `goals["T@2"].wiki` 对应的原件。
原件或前提改变会使相关路线失效，完整独立路线仍可用。审查身份由宿主和研究者保管，
程序核对记录及摘要的一致性，不能独立认证文件的作者或判断数学正确性。
运行输出 `proof_verdict` 仍为 `null`。`check_claim --handoff` 拒绝缺少绑定的旧回执。

## 旧版独立 Wiki 和 W7 的单条回执

下例用于兼容已有的单条审查记录。旧格式的 `reusable` 只反映原命题在原作用域内的
结构与证据可追溯性。它没有新运行的上下文和审稿独立性绑定，无法授权 Math Loop。

1. 用 `python tools/research_wiki.py init research-wiki` 初始化一次。已有项目保留原 Wiki。
   安装时保留仓库中的 `tools/claim_ledger.py` 和 `skills/aris-analysis/scripts/routes.py`。
2. 在 `prompts/<run>/` 里保存审查原件。由 `proof-checker` 为每个已独立审查的命题
   单独写一份 JSON 回执。先登记引理，再登记主定理。每条路线给出完整的前提列表和
   本路线的非空审查文件。文件路径相对回执解析。自足证明用 `"needs":[]`。
3. 以下示例假定已登记 `compact@1`、`modulus@1` 和 `estimate@1`，且两个原件均存在。
   使用真实审查记录替换示例。`scope` 应写全可测结构、参数范围、量词、拓扑及其他适用条件。

```json
{
  "target": "headline@2",
  "statement": "S_h converges uniformly on K",
  "scope": "K compact, fixed parameter family, common modulus",
  "status": "verified",
  "routes": [
    {"name": "finite-net", "needs": ["compact@1", "modulus@1"], "trace": "net-review.md"},
    {"name": "estimate", "needs": ["estimate@1"], "trace": "estimate-review.md"}
  ]
}
```

```bash
python tools/research_wiki.py add_claim research-wiki --slug headline --version 2 \
  --name "Uniform convergence" --status verified --provenance prompts/run-2/headline.json \
  --statement "S_h converges uniformly on K" \
  --scope "K compact, fixed parameter family, common modulus" --update-on-exist
```

`--depends-on` 可以省略，Wiki 会按回执的前提并集记录关系。若提供，必须与并集相符。
普通 `depends_on` 边只表达关系，不能证明路线已审查。补录新依赖后应重审相关路线。
`uses`、`supports`、`invalidates` 和 `refutes` 等图关系不改变证明状态。

撤回共同连续模引理并在新进程中复查。只要独立估计路线和全部原件仍有效，
`finite-net` 会列出 `modulus@1` 待复审，`estimate` 仍可用。

```bash
python tools/research_wiki.py add_claim research-wiki --slug modulus --version 1 \
  --name "Common modulus" --status retracted --update-on-exist
python tools/research_wiki.py check_claim research-wiki headline@2
```

`check_claim` 允许用 `--changed estimate@1` 临时模拟变化。仅检查结构或定位候选回路时，
可直接运行下方命令。离线 `snapshot_witness` 不会读取原件，也不能替代新会话复查。

```bash
python skills/aris-analysis/scripts/routes.py research-wiki/graph/claims.jsonl WIKI@1 headline@2
```

## 原猜想、修正版和旧 Wiki

- 证伪时把回执的 `status` 设为 `refuted`，删除 `routes`，加入 `"counterexample":"counterexample.md"`。
  原件须核对原假设并给出结论的精确否定。例如 `h sin(t/h)` 一致趋于零，零点导数恒为 1。
  发现证明缺口时登记 `unproven`。依赖尚未核验的外部定理时登记 `sound-modulo-imports`。
- 修改命题或假设时增加 `--version` 并用 `--update-on-exist` 更新当前页。先记录
  `unproven`，用 `--depends-on stability,consistency` 登记新义务，审查后再填本版本回执。`derived_from` 只追踪沿革。
  旧证据、反例和依赖不会自动移到新命题。将 `CompactUniform.lean` 用到新的算子族时，
  重新核对共同连续模、像集紧性、极限与参数范围。训练梯度另立命题。
- 旧版无回执的 `verified` 页面保留历史标签。用 `rebuild_index` 和 `rebuild_query_pack`
  刷新视图。先恢复原件并逐项匹配，再重新登记。禁止把旧状态批量转为已复核。
  在同一 Wiki 中串行写入，保留运行目录和原始文件。移机时保持相对目录结构。
- 论文或教材的外部引用使用[知识库](../plugins/aris-knowledge/README.md)返回的完整
  `reference`。应用前复核原文、版本和假设。正式投稿还要按[审计契约](../skills/shared-references/assurance-contract.md)
  覆盖稿件依赖。研究结果和同预算记忆回放参见[测量说明](../tools/meta_opt/README.md)。

## 预览、应用和撤销旧页面迁移

```bash
python tools/research_wiki.py migrate_claims research-wiki
python tools/research_wiki.py migrate_claims research-wiki --apply
python tools/research_wiki.py check_claim research-wiki old@1
python tools/research_wiki.py migrate_claims research-wiki --rollback
```

默认仅预览。应用时只给账本尚未收录的旧页面建立 `graph/legacy-claims.json` 待查清单。
有原版本号时沿用，缺版本号时按 `@1` 编目。编码或版本无法识别的条目列入 `skipped`。
所有旧状态仅供历史查询，对应的 `check_claim` 返回退出码 1。重复应用不会追加条目。
撤销只移除带正确格式及校验值的清单。已有清单被改动时停止覆盖或删除，先保存并人工核查。
这三个操作均不改动页面、声明账本、边、日志或审查原件。

## 本地验收

```bash
python -m pytest -q tests/test_loop_proof.py tests/test_claim_reuse.py tests/test_math_rag_revisions.py tests/test_verify_paper_audits.py tests/test_meta_measurement.py
python tools/check_compact_uniform.py /path/to/mathlib4 --fetch-cache
```

第二条命令要求 Mathlib v4.19.0 对应的 Git 检出和 Lean 4.19.0，按实际导入拉取缓存。
测试使用临时合成审查记录，覆盖新进程复查、撤回、原件变更、版本隔离与循环引用。
