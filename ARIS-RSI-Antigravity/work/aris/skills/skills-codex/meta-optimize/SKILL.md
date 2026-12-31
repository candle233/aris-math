---
name: meta-optimize
description: "Analyze ARIS usage logs and propose optimizations to SKILL.md files, reviewer prompts, and workflow defaults. Outer-loop harness optimization inspired by Meta-Harness (Lee et al., 2026). Use when user says \"优化技能\", \"meta optimize\", \"improve skills\", \"分析使用记录\", or wants to optimize ARIS's own harness components based on accumulated experience."
argument-hint: "[target-skill-or-all]"
allowed-tools: Bash(*), Read, Grep, Glob, mcp__antigravity__antigravity, mcp__antigravity__antigravity-reply, mcp__grok__grok, mcp__grok__grok-reply, mcp__claude-review__review, mcp__claude-review__review_reply, mcp__claude-review__review_start, mcp__claude-review__review_reply_start, mcp__claude-review__review_status
---

# Meta-Optimize: Outer-Loop Harness Optimization for ARIS

> **Before each reviewer slot**, follow [Selectable Reviewers](../shared-references/reviewer-backends.md):
> resolve invocation → `.aris/reviewer.json` → Codex default (fresh native reviewer)
> with `reviewer_route.py` through the canonical helper resolver, preserving this
> slot's tier, fresh contexts, source/image inputs and deterministic gates.
> Codex examples/pins below apply only to `backend=codex`; other routes use their
> own first-call/reply contract. Save the route and actual returned identity;
> unavailable selections are `REVIEW_UNAVAILABLE`. Classify acceptance from actual
> families/completion/scope. Forward invocation reviewer/model/effort overrides
> to reviewer-bearing children. Generation workers are unchanged.


Analyze accumulated usage logs and propose optimizations for: **$ARGUMENTS**

## Privilege boundary — this skill is a READ-ONLY PRODUCER

meta-optimize **proposes**; it does not **land**. Mutating the skill corpus is the
exclusive job of the separate, human-invoked skill [`/meta-apply`](../meta-apply/SKILL.md).

- **No `Write`/`Edit` tool.** This mirror matches mainline's read-only tool grant: it
  writes only reports and staged patch files under `.aris/meta/`.
- **No apply step and no self-approval.** Protected boundaries (permissions, budgets,
  graders, acceptance thresholds, holdout sets, and core RSI algorithms) may never be
  modified or self-approved; core algorithm ideas are emitted as `PROPOSAL_ONLY` for
  maintainer decision.
- **Integrity backstop:** resolve `$ARIS_REPO` from `.aris/installed-skills-codex.txt`
  and verify corpus provenance via `python3 "$ARIS_REPO/tools/provenance.py" verify <target>`.

## Context

ARIS is a **research harness** — a system of skills, bridges, workflows, and artifact contracts that wraps around LLMs to orchestrate research. This skill implements a prototype **outer loop** that observes how the harness is used and proposes improvements to the harness itself (not to the research artifacts it produces).

Inspired by Meta-Harness (Lee et al., 2026): the key insight is that harness design matters as much as model weights, and harness engineering can be partially automated by logging execution traces and using them to guide improvements.

## What This Skill Optimizes (Harness Components)

| Component | Example | Optimizable? |
|-----------|---------|:---:|
| SKILL.md prompts | Reviewer instructions, quality gates, step descriptions | Yes |
| Default parameters | `difficulty: medium`, `MAX_ROUNDS: 4`, `threshold: 6/10` | Yes |
| Convergence rules | When to stop the review loop, retry counts | Yes |
| Workflow ordering | Skill chain sequence within a workflow | Yes |
| Artifact schemas | What fields go in EXPERIMENT_LOG.md, idea-stage/IDEA_REPORT.md | Cautious |
| MCP bridge config | Which reviewer model, routing rules | No (infra) |

**Not optimized**: The research artifacts themselves (papers, code, experiments). That's what the regular workflows do.

## Prerequisites

1. **Logging must be active.** Codex mirror installs do not create Claude Code hooks. Provide `.aris/meta/events.jsonl` from a Codex-compatible event logger (such as `$ARIS_REPO/tools/meta_opt/event_store.py log` / `event_store.py replay`), an external wrapper, or a manually exported trace log before running this skill. Global raw mirroring is **disabled by default** (`ARIS_META_GLOBAL_MODE=off`); project-local records minimize raw payloads unless `ARIS_META_LOG_VERBOSE=1`.
2. **Sufficient data & honest accounting.** The readiness usage reminder fires at **≥ 5 explicit successful skill invocations** since the last optimization (explicit failures enter diagnostics instead of counting as successes; legacy v1 `skill_invoke` rows without `outcome` remain `unknown`). **Complete workflow runs** are counted strictly from independent `workflow_complete` evidence and reported as `unknown` when absent.

## Workflow

### Step 0: Check Data Availability

```bash
EVENTS_FILE=".aris/meta/events.jsonl"
if [ ! -f "$EVENTS_FILE" ]; then
    echo "ERROR: No event log found at $EVENTS_FILE"
    echo "Enable Codex-compatible logging first: create .aris/meta/events.jsonl via event_store.py replay/log or your Codex wrapper."
    exit 1
fi

if [ -z "${ARIS_REPO:-}" ] && [ -f .aris/installed-skills-codex.txt ]; then
    ARIS_REPO=$(awk -F'\t' '$1=="repo_root"{print $2; exit}' .aris/installed-skills-codex.txt 2>/dev/null) || true
fi
EVENT_STORE=""
[ -n "${ARIS_REPO:-}" ] && [ -f "$ARIS_REPO/tools/meta_opt/event_store.py" ] && EVENT_STORE="$ARIS_REPO/tools/meta_opt/event_store.py"
[ -z "$EVENT_STORE" ] && [ -f ".aris/tools/meta_opt/event_store.py" ] && EVENT_STORE=".aris/tools/meta_opt/event_store.py"
[ -z "$EVENT_STORE" ] && [ -f "tools/meta_opt/event_store.py" ] && EVENT_STORE="tools/meta_opt/event_store.py"
[ -n "$EVENT_STORE" ] || { echo "ERROR: event_store.py unresolved" >&2; exit 1; }
python3 "$EVENT_STORE" summarize --project .

BOTTLENECK_LOG=".aris/meta/bottleneck_log.jsonl"
if [ -f "$BOTTLENECK_LOG" ]; then
    echo "🧭 Prior cycle's bottleneck: $(tail -1 "$BOTTLENECK_LOG")"
fi
```

Keep the three judgments separate:
- **Diagnostic alert**: explicit skill/MCP/tool failures, corrupted JSONL lines, and legacy `unknown` outcomes remain visible even when explicit successes < 5.
- **Data sufficiency**: explicit successes >= 5 triggers a usage reminder; `complete_workflows` stays `unknown` without independent completion evidence.
- **Promotion authorization**: always `false` in `meta-optimize`.

### Step 1: Analyze Usage Patterns

Read `.aris/meta/events.jsonl` and compute:

**Frequency analysis:**
- Which skills are invoked most often?
- Which slash commands do users type most?
- What parameter overrides are most common? (These suggest bad defaults.)

**Failure analysis:**
- Which tools fail most often? In which skills?
- What error patterns repeat? (OOM, import, compilation, timeout)
- How many auto-debug retries per workflow run?

**Convergence analysis (for auto-review-loop):**
- Average rounds to reach threshold
- Score trajectory shape (fast improvement? plateau? oscillation?)
- Which review round catches the most critical issues?
- Do users override difficulty mid-run?

**Human intervention analysis:**
- Where do users interrupt with manual prompts during workflows?
- What manual corrections do users make most? (These indicate skill gaps.)

**Model-delta analysis (harness diet):**
- Has the session model or the pinned reviewer model changed since a skill's
  SKILL.md was last touched? A model bump is a **trigger to re-read, not
  evidence by itself**: a deletion proposal must cite TARGET-SPECIFIC evidence
  (a capability-specific release note, or repeated post-bump event-log behavior
  showing the scaffold is unused). **Never deletion candidates**: privilege
  boundaries, acceptance/review gates, corpus/provenance rules, output
  contracts, safety checks. The diet targets model-compensation scaffolding
  only — a capability the new model has natively is pure overhead. A harness
  that only ever grows is a harness nobody is re-reading.

**Trigger-rate analysis (measured, not from the event log):** the log shows
which skills were USED, not which were WANTED-but-omitted. Mainline ships
`tools/meta_opt/trigger_eval.py`, which measures Claude Code's skill triggering
via `claude -p` probes (trigger / confusion / miss). It is Claude-Code-specific
— there is no equivalent `codex` skill-selection probe yet, so for a Codex
executor treat trigger-rate as a mainline signal, not a step you run here.
Measure-only regardless: a low rate is INPUT to a proposal, never a self-applied
rewrite; the confusion matrix (which sibling a query lands on) points at
disambiguation, not "make it pushier".

**Research-error & conditional experience analysis (math/theory workflows):**
- When structured research observations exist (e.g. via `tools/meta_opt/research_rsi.py`),
  group repeated failures by traceable object ID, version, and assumption set.
- Separate system/tool faults, invalid inputs, legitimate mathematical negative findings /
  counterexamples, and insufficient evidence.
- Attach applicability and invalidation conditions to recorded experience so retrieval
  re-verifies across information-set, assumption, or version changes.

Present findings as a structured summary table.

### Step 1.5: Name the Current Bottleneck

Synthesize the Step-1 analyses into **one sentence naming the single
most-limiting pipeline stage right now** — e.g. "planning", "verification
quality", "experiment execution reliability", "writing polish" — with evidence.
The bottleneck always moves: coding → planning → verification → taste. Step 2's
ranked table should read as sub-fixes for this one named constraint.

Append the verdict to the append-only ledger `.aris/meta/bottleneck_log.jsonl`
(never edit or delete prior lines — succession history is the point):

```bash
mkdir -p .aris/meta
# json.dumps, NOT hand-interpolated shell strings: bottleneck/evidence are
# natural language — a stray quote must not break the JSONL (or the shell).
python3 - <<'PY'
import json, datetime
entry = {
    "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
    "cycle": 3,
    "bottleneck": "verification quality",
    "evidence": "review rounds plateau at 6/10 while tool failures are rare",
    "top_patch_ids": ["P1", "P2"],
}
with open(".aris/meta/bottleneck_log.jsonl", "a", encoding="utf-8") as fh:
    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
PY
```

On the next run, read the last line first and open the report by stating
whether that bottleneck was resolved and what it has moved to.

### Step 2: Identify Optimization Targets

Based on Step 1, rank optimization opportunities by expected impact:

```markdown
## Optimization Opportunities (ranked)

| # | Target | Signal | Proposed Change | Expected Impact |
|---|--------|--------|-----------------|-----------------|
| 1 | auto-review-loop default threshold | Users override to 7/10 in 60% of runs | Change default from 6/10 to 7/10 | Fewer manual overrides |
| 2 | experiment-bridge retry count | 40% of runs hit max retries on OOM | Add OOM-specific recovery (reduce batch size) | Fewer failed experiments |
| 3 | paper-write de-AI patterns | Users manually fix "delve" in 80% of runs | Add "delve" to default watchword list | Fewer manual edits |
| 4 | experiment-bridge Phase-2 hand-holding steps | Model bump; scaffold untouched for 2 generations; zero failures in the guarded steps | **DELETE steps N–M — the new model does this unprompted** | Smaller harness, less drift surface |
```

The Proposed-Change column is explicitly allowed to be a **deletion** — "DELETE
step N, new model does this for free" is a first-class optimization.

If `$ARGUMENTS` specifies a target skill, focus analysis on that skill only.
If `$ARGUMENTS` is empty or "all", analyze all skills with sufficient data.

### Step 3: Generate Patch Proposals

For each optimization target, generate a concrete diff:

```diff
--- a/skills/auto-review-loop/SKILL.md
+++ b/skills/auto-review-loop/SKILL.md
@@ -15,7 +15,7 @@
 ## Constants
 
-- **SCORE_THRESHOLD = 6** — Minimum review score to accept.
+- **SCORE_THRESHOLD = 7** — Minimum review score to accept. (Raised based on usage data: 60% of users overrode to 7+.)
```

**Rules for patch generation:**
- One patch per optimization target
- Each patch must include a comment explaining WHY (with data from the log)
- Patches must be minimal — change only what the data supports
- Never change artifact schemas or MCP bridge config in v1
- Never change behavior that would break existing user workflows
- **Anti-self-poisoning screen:** resolve `$ARIS_REPO` from
  `.aris/installed-skills-codex.txt`, then run
  `$ARIS_REPO/tools/capture_filter.py` (or project-local
  `tools/capture_filter.py`) against each proposed patch rationale. If it flags
  an environment failure, transient error, negative tool-capability claim, or
  one-off narrative, rewrite the proposal to the fix/config/workaround or drop
  it. Warn-and-skip only when the helper cannot be resolved. See
  [`capture-antipatterns.md`](../shared-references/capture-antipatterns.md).

### Step 4: Fresh Review of Patches (same-family stays provisional)

Send each patch to GPT-6-Astra xhigh for adversarial review:

> Resolve this reviewer slot first; the following is the `backend=codex` example.

```text
spawn_agent:
  model: gpt-6-astra
  reasoning_effort: xhigh
  message: |
    You are reviewing a proposed optimization to an ARIS SKILL.md file.
    
    ## Original Skill (relevant section)
    [paste original]
    
    ## Proposed Patch
    [paste diff]
    
    ## Evidence from Usage Log
    [paste summary stats]
    
    Review this patch:
    1. Does the evidence support the change?
    2. Could this change hurt other use cases?
    3. Is the change minimal and safe?
    4. Score 1-10: should this be applied?
    
    If score < 7, explain what additional evidence would be needed.

    === SCOPE LIMITS (these bound what you PROPOSE, never what you look for) ===
    Report anything that is actually wrong here — including a rare-looking case, if
    this repo actually produces it. Then keep the fix in scope:
    1. This is a RESEARCH-WORKFLOW tool, not a security paper. Verification is
       welcome; over-defense is not. Assume a cooperating operator on their own
       machine — a malicious local user is NOT in the threat model.
    2. Do NOT propose SHA / hash / content-fingerprint / digest-binding schemes.
       Reporting a real defect in hashing code that already exists is fine.
    3. NO speculative machinery: do not add feature flags, migration frameworks,
       compat layers, wrappers, pins, or similar mechanisms unless evidence shows
       a current repo defect they fix or an explicit existing invariant they must
       preserve. "Load-bearing", "compatibility", and "not scaffolding" are labels,
       not evidence. Point to the failing path/artifact or invariant, and check the
       proposal's factual premises, such as whether a named package version exists.
    4. NO corner-case obsession: exotic encodings, symlink races, RTL text and
       millisecond races are out of scope unless you can show the case arises here.
    5. Where a rubric or checklist is genuinely needed, do not over-mechanize
       judgement. A clear sentence a human reads beats a scored table nobody
       maintains.
    Exception: code that runs remote commands, starts a network service, or installs
    an MCP server runs on the user's machine with their credentials — trust-boundary
    findings there are in scope and the default is strict.
    Say plainly when something is correct. Do not manufacture findings.
```

### Step 5: Present Results

Output a structured report:

```markdown
# ARIS Meta-Optimization Report

**Date**: [today]
**Data**: [N] events, [M] skill invocations, [K] sessions
**Target**: [skill name or "all"]

## Current Bottleneck

**[one-phrase name]** — [one-line evidence]. Prior cycle's bottleneck: [name —
resolved by <patch ids> / unresolved / first recorded cycle]. (Ledger:
`.aris/meta/bottleneck_log.jsonl`)

## Proposed Changes

### Change 1: [title]
- **Target**: [skill/file:line]
- **Signal**: [what the data shows]
- **Patch**: [diff]
- **Reviewer Score**: [X/10]
- **Reviewer Notes**: [summary]
- **Status**: ✅ Recommended / ⚠️ Needs more data / ❌ Rejected

### Change 2: ...

## Changes NOT Made (insufficient evidence)
- [pattern observed but too few samples]

## Recommendations
- [ ] Apply Change 1 (reviewer approved)
- [ ] Collect more data for Change 3 (need N more runs)
- [ ] Consider manual review of Change 2

## Next Steps
After reviewing the report, stage approved diffs under `.aris/meta/pending/` and run `/meta-apply` to judge & land them (no in-skill apply).
```

### Step 6: Stage approved patches for `/meta-apply` (NO in-skill apply)

This skill does **not** apply anything directly. Never modify permissions, budgets,
graders, acceptance thresholds, holdout sets, or core self-improvement algorithms
(emit `PROPOSAL_ONLY` for maintainer review). After the user approves specific changes
within authorized scope from the Step-5 report:

1. Write each approved change `N`'s unified diff to `.aris/meta/pending/<NN>_<skill>.diff` and append `{patch: "<NN>_<skill>.diff", target: "<corpus path>", author_model: "<executor>", advisory_screen: "pass|kill", advisory_reason: "<one line>"}` to `.aris/meta/pending/manifest.jsonl`.
2. Tell the user: *"Staged M patches. Run `/meta-apply` to judge & land them."*

Backup, fresh jury-at-landing, apply, provenance stamp, and logging all happen exclusively inside [`/meta-apply`](../meta-apply/SKILL.md).

**Never auto-apply without user approval.**

## Key Rules

- **Log-driven, not speculative.** Every proposed change must cite specific data from the event log. No "I think this would be better."
- **Minimal patches.** Change one thing at a time. Don't rewrite entire skills — the one sanctioned large edit is a scaffolding **deletion** backed by TARGET-SPECIFIC model-delta evidence (capability-specific release note, or repeated post-bump event-log behavior; a model-name change alone is never sufficient). Privilege boundaries, acceptance gates, corpus/provenance rules, output contracts, and safety checks are never deletion candidates. Deletions go through the same review + approval gates.
- **Reviewer-gated.** Every patch goes through a fresh selected review before recommendation; same-family positives remain provisional.
- **Reversible.** Always back up before applying. Always log what changed.
- **User-approved.** Never auto-apply. Present, explain, let the user decide.
- **Honest about uncertainty.** If the data is insufficient, say so. Don't optimize on noise.
- **Portable.** Optimizations should improve the skill for all users, not just one user's style. If a change seems user-specific, flag it.

## Event Schema Reference

The project-local log at `.aris/meta/events.jsonl` contains minimized v2 JSONL records (raw prompts/args/commands are omitted by default unless `ARIS_META_LOG_VERBOSE=1`; global raw mirroring is disabled by default):

```jsonl
{"schema_version":2,"event_id":"evt-...","dedup_key":"tool:PostToolUse:s1:t1","ts":"2026-12-30T19:00:00.123456Z","session":"s1","hook_event":"PostToolUse","event":"skill_invoke","tool":"Skill","tool_type":"skill","skill":"proof-checker","outcome":"success","research_verdict":"unknown","workflow_status":"unknown","source_origin":"codex_wrapper","source_version":"meta-opt/2.0"}
{"schema_version":2,"event_id":"evt-...","dedup_key":"tool:PostToolUseFailure:s1:t2","ts":"2026-12-30T19:00:01.000000Z","session":"s1","hook_event":"PostToolUseFailure","event":"skill_invoke","tool":"Skill","tool_type":"skill","skill":"proof-checker","outcome":"failure","failure_reason":"timeout","research_verdict":"unknown","workflow_status":"unknown","source_origin":"codex_wrapper","source_version":"meta-opt/2.0"}
{"schema_version":2,"event_id":"evt-...","dedup_key":"explicit:wf-1","ts":"2026-12-30T19:05:00.000000Z","session":"s1","hook_event":"WorkflowComplete","event":"workflow_complete","workflow_id":"wf-1","workflow_status":"completed","completion_evidence_present":true,"outcome":"success","research_verdict":"unknown","source_origin":"codex_wrapper","source_version":"meta-opt/2.0"}
{"schema_version":2,"event_id":"evt-...","dedup_key":null,"ts":"2026-12-30T19:00:00.000000Z","session":"s1","hook_event":"SessionStart","event":"session_start","outcome":"observed","source":"startup","model":"gpt-6-astra","source_origin":"codex_wrapper","source_version":"meta-opt/2.0"}
```

Legacy v1 rows lacking `outcome` remain readable; historical `skill_invoke` rows without `outcome` stay `unknown` (never backfilled as `success`).

## Triggering

This skill is NOT part of the standard W1→W1.5→W2→W3→W4 pipeline. It is a **maintenance workflow** with three trigger mechanisms:

1. **Passive logging** (project-local, minimized by default): wrapper scripts or `tools/meta_opt/event_store.py replay` record v2 events to `.aris/meta/events.jsonl`. Global raw mirroring is off by default (`ARIS_META_GLOBAL_MODE=off`).

2. **Automatic readiness check**: `check_ready.sh` counts **explicit successful** skill invocations since the last `/meta-optimize` cursor (deduplicated by `dedup_key`, safe for same-second events and log rotation). If ≥5 explicit successes have accumulated, it prints a reminder:
   ```
   📊 ARIS has logged 5 successful skill invocations since last optimization (complete workflow runs: unknown). Run /meta-optimize to review usage and diagnostics.
   ```
   Explicit failures enter diagnostics (`check_ready.sh --diagnostics`) rather than firing the usage reminder. Model-delta reminders fire independently when `.last_optimize_model` differs from the latest `session_start` model. Both are **suggestions only**.

3. **Manual trigger**: User runs `/meta-optimize` when they see the reminder or whenever they want.

**After each `/meta-optimize` run**, resolve `$EVENT_STORE` (via `$ARIS_REPO/tools/meta_opt/event_store.py` from `.aris/installed-skills-codex.txt`) and update the cursor atomically with `python3 "$EVENT_STORE" mark-optimized --project .` (writes `.last_optimize`, `.last_optimize_cursor.json`, and `.last_optimize_model`).

## Acknowledgements

Inspired by [Meta-Harness](https://arxiv.org/abs/2603.28052) (Lee et al., 2026) — end-to-end optimization of model harnesses via filesystem-based experience access and agentic code search.

## Output Protocols

> Follow these shared protocols for all output files:
> - **[Output Versioning Protocol](../shared-references/output-versioning.md)** — write timestamped file first, then copy to fixed name
> - **[Output Manifest Protocol](../shared-references/output-manifest.md)** — maintain `MANIFEST.md` only above the 15-artifact threshold
> - **[Output Language Protocol](../shared-references/output-language.md)** — respect the project's language setting

## Review Tracing

After each reviewer agent call, save the trace following `shared-references/review-tracing.md` (Policy C — forensic; never silently skip). Use `save_trace.sh` (resolved per the chain in `shared-references/integration-contract.md` §2) or write files directly to `.aris/traces/<skill>/<date>_run<NN>/`. Respect the `--- trace:` parameter (default: `full`).
