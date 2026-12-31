---
name: meta-optimize
description: "Analyze ARIS usage logs and propose optimizations to SKILL.md files, reviewer prompts, and workflow defaults. Outer-loop harness optimization inspired by Meta-Harness (Lee et al., 2026). Use when user says \"优化技能\", \"meta optimize\", \"improve skills\", \"分析使用记录\", or wants to optimize ARIS's own harness components based on accumulated experience."
argument-hint: "[target-skill-or-all | --research-run RUN]"
allowed-tools: Bash(*), Read, Write, Edit, Grep, Glob, mcp__antigravity__antigravity, mcp__antigravity__antigravity-reply, mcp__grok__grok, mcp__grok__grok-reply, mcp__claude-review__review, mcp__claude-review__review_reply, mcp__claude-review__review_start, mcp__claude-review__review_reply_start, mcp__claude-review__review_status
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

## Optional public replay for math research

On `--research-run RUN`, use this branch alone. Resolve `$ARIS_REPO` from
the `repo_root` entry in `.aris/installed-skills-codex.txt` and check that the helper exists. No telemetry or hooks are required.

```bash
RSI="$ARIS_REPO/tools/meta_opt/loop_governance.py"
python3 "$RSI" replay --root "$PWD" --run "$RUN"
```

Repeat `--run` to pool named runs. Use `propose` in place of `replay` to
extract proposals alone. For an explicit rollback drill on one run, use
`python3 "$RSI" rollback --root "$PWD" --run "$RUN" --changed "$NODE"`.
Keep the private proposal and failure details in the reported project
directory. Summarize the triggering event IDs, errors per arm, costs,
negative control and any affected claims. Report only public synthetic
behavior. Stop here, without staging a patch, issuing a proof verdict,
calling a reviewer or invoking `/meta-apply`.

## Prerequisites

1. **Logging must be active.** Codex mirror installs do not create Claude Code hooks. Provide `.aris/meta/events.jsonl` from a Codex-compatible event logger, an external wrapper, or a manually exported trace log before running this skill.
2. **Sufficient data.** Use at least 5 recorded skill attempts for usage analysis. A completed workflow requires its own outcome record. The paired scorer can run independently.

## Workflow

### Step 0: Check Data Availability

```bash
EVENTS_FILE=".aris/meta/events.jsonl"
if [ ! -f "$EVENTS_FILE" ]; then
    echo "ERROR: No event log found at $EVENTS_FILE"
    echo "Enable Codex-compatible logging first: create .aris/meta/events.jsonl from your Codex wrapper, external event logger, or exported trace log."
    exit 1
fi

EVENT_COUNT=$(wc -l < "$EVENTS_FILE")
SKILL_INVOCATIONS=$(grep -cE '"(event|tool_kind)" *: *"skill_invoke"' "$EVENTS_FILE" || true)
SESSIONS=$(grep -cE '"event" *: *"session_start"' "$EVENTS_FILE" || true)

echo "📊 Event log: $EVENT_COUNT events, $SKILL_INVOCATIONS skill attempts, $SESSIONS sessions"

if [ "$SKILL_INVOCATIONS" -lt 5 ]; then
    echo "⚠️  Insufficient data (<5 skill attempts). Continue using ARIS normally and re-run later."
    exit 0
fi
```

### Step 1: Analyze Usage Patterns

Count skill attempts by `tool_kind`, falling back to `event` for legacy rows.
Group tool successes and failures by `tool_status`. Legacy Skill and Codex
events without status have unknown outcomes. Count slash commands by name.
Where separate local traces support them, report recurring error categories,
retries per run, convergence by review round, frequent parameter overrides
and manual corrections. Mark missing evidence explicitly. Keep raw traces
out of global logs and reviewer prompts.

**Research outcomes and paired replay.** Use `tools/meta_opt/paired_replay.py`
and its adjacent `README.md` in the repository. Record ordinary runs with
`observe .aris/meta/runs.jsonl` from stdin. A proof-search timeout, a correct
counterexample and an incomplete workflow can coexist.

Before claiming measured improvement, freeze the development set and prior
records. Collect new held-out tasks twice in isolated sessions with memory
off/on under the same model and budget. Keep reference answers hidden.
Use `record PLAN OUTCOMES` for each blindly graded arm, then run
`assess PLAN OUTCOMES`. Report each family's paired changes and denominators
for repeated misuse, false passes, false blocks, unresolved cases, incomplete
workflows, tokens and time. Trace which old record moved which check.
Only `candidate_gain` supports a tentative gain on those cases. Missing data,
regressions or an untraced change cannot support a gain. Preserve fresh
review and human landing for every patch.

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

**Periodic corpus self-simplification (anti-bloat audit):**
- Recursive self-improvement includes **self-simplification**, not only adding
  rules. Resolve `$ARIS_REPO` from `.aris/installed-skills-codex.txt` (or
  `$HOME/.aris/repo`) and run
  `python3 "$ARIS_REPO/tools/meta_opt/skill_hygiene.py" prune --skills-dir skills/skills-codex --events .aris/meta/events.jsonl`
  (or project-local `tools/meta_opt/skill_hygiene.py`) to surface:
  1. **Merge candidates** (overlapping descriptions/workflows),
  2. **Demote-to-reference candidates** (static domain guidance better kept as on-demand `references/*.md` or a script), and
  3. **Retire/archive candidates** (non-protected zero-use skills over sufficient sessions).
  Protected safety/audit/formalization gates remain exempt; all simplification
  proposals still require fresh review and human `/meta-apply`.

**Trigger-rate analysis (measured, not from the event log):** the log shows
which skills were USED, not which were WANTED-but-omitted. Mainline ships
`tools/meta_opt/trigger_eval.py`, which measures Claude Code's skill triggering
via `claude -p` probes (trigger / confusion / miss). It is Claude-Code-specific
— there is no equivalent `codex` skill-selection probe yet, so for a Codex
executor treat trigger-rate as a mainline signal, not a step you run here.
Measure-only regardless: a low rate is INPUT to a proposal, never a self-applied
rewrite; the confusion matrix (which sibling a query lands on) points at
disambiguation, not "make it pushier".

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
- **New-Skill admission gate (anti-bloat — 6 mandatory checks):** before
  proposing to create ANY new Skill, evaluate it via
  `python3 "$ARIS_REPO/tools/meta_opt/skill_hygiene.py" admit --proposal '<json>'`.
  Require all 6 gates: (1) recurring independent research task, (2) independent
  input/output/execution workflow, (3) not solvable by adding `references/*.md`
  to an existing skill, (4) not solvable by a Python script/CLI/MCP tool,
  (5) independent positive/negative/counterexample acceptance tests, and
  (6) measurable expected quality or cost gain. Route failed gate 3 to a
  reference (`ROUTE_TO_REFERENCE`), failed gate 4 to a script/tool
  (`ROUTE_TO_SCRIPT_OR_TOOL`), and reject otherwise (`REJECT_ANTI_BLOAT`).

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

## Research outcomes

[Separate tool status, mathematical outcome and workflow completion. Give
the replay status, per-family results, trace IDs and local plan and ledger
paths when available. Otherwise mark the effect unmeasured.]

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

This skill does **not** apply anything directly. After the user approves specific changes from the Step-5 report:

1. Write each approved change `N`'s unified diff to `.aris/meta/pending/<NN>_<skill>.diff` and append `{patch: "<NN>_<skill>.diff", target: "<corpus path>", author_model: "<executor>", advisory_screen: "pass|kill", advisory_reason: "<one line>"}` to `.aris/meta/pending/manifest.jsonl`.
   For a measured memory gain, add `replay_plan` and `replay_outcomes`
   paths to that row so the applier can rerun the comparison.
2. Tell the user: *"Staged M patches. Run `/meta-apply` to judge & land them."*

Backup, fresh jury-at-landing, apply, provenance stamp, and logging all happen exclusively inside [`/meta-apply`](../meta-apply/SKILL.md).

**Never auto-apply without user approval.**

## Key Rules

- **Log-driven, not speculative.** Every proposed change must cite specific data from the event log. No "I think this would be better."
- **Minimal patches.** Change one thing at a time. Don't rewrite entire skills — the one sanctioned large edit is a scaffolding **deletion** backed by TARGET-SPECIFIC model-delta evidence (capability-specific release note, or repeated post-bump event-log behavior; a model-name change alone is never sufficient). Privilege boundaries, acceptance gates, corpus/provenance rules, output contracts, and safety checks are never deletion candidates. Deletions go through the same review + approval gates.
- **Light framework, growing knowledge (anti-bloat).** Keep Skills lean and workflow-focused; store static domain rules in on-demand `references/*.md`, external literature in shared RAG (`aris-knowledge`), and deterministic checks in Python scripts/MCP tools. Enforce the 6-gate new-skill admission check and periodic merge/demote/retire self-simplification.
- **Reviewer-gated.** Every patch goes through a fresh selected review before recommendation; same-family positives remain provisional.
- **Reversible.** Always back up before applying. Always log what changed.
- **User-approved.** Never auto-apply. Present, explain, let the user decide.
- **Honest about uncertainty.** If the data is insufficient, say so. Don't optimize on noise.
- **Portable.** Optimizations should improve the skill for all users, not just one user's style. If a change seems user-specific, flag it.

## Event Schema Reference

Example project events in `.aris/meta/events.jsonl` follow. Omit arguments,
tool inputs, prompt text and responses. Keep session, skill and model IDs
local. The global log receives only day, event and coarse tool statistics.

```jsonl
{"ts":"...","session":"s1","event":"skill_invoke","tool":"Skill","tool_kind":"skill_invoke","tool_status":"success","skill":"proof-checker"}
{"ts":"...","session":"s1","event":"tool_failure","tool":"Skill","tool_kind":"skill_invoke","tool_status":"failure","skill":"proof-checker"}
{"ts":"...","session":"s1","event":"tool_failure","tool":"Bash","tool_kind":"tool_call","tool_status":"failure"}
{"ts":"...","session":"s1","event":"slash_command","command":"/proof-checker"}
{"ts":"...","session":"s1","event":"user_prompt"}
{"ts":"...","session":"s1","event":"session_start","model":"model-v1"}
{"ts":"...","session":"s1","event":"session_end"}
```

## Triggering

A Codex-compatible event logger or wrapper must supply these events.
Run `/meta-optimize` manually. A wrapper may remind the user after five new
attempts. No reminder authorizes automatic changes.

## Acknowledgements

Inspired by [Meta-Harness](https://arxiv.org/abs/2603.28052) (Lee et al., 2026) — end-to-end optimization of model harnesses via filesystem-based experience access and agentic code search.

## Output Protocols

> Follow these shared protocols for all output files:
> - **[Output Versioning Protocol](../shared-references/output-versioning.md)** — write timestamped file first, then copy to fixed name
> - **[Output Manifest Protocol](../shared-references/output-manifest.md)** — maintain `MANIFEST.md` only above the 15-artifact threshold
> - **[Output Language Protocol](../shared-references/output-language.md)** — respect the project's language setting

## Review Tracing

After each reviewer agent call, save the trace following `shared-references/review-tracing.md` (Policy C — forensic; never silently skip). Use `save_trace.sh` (resolved per the chain in `shared-references/integration-contract.md` §2) or write files directly to `.aris/traces/<skill>/<date>_run<NN>/`. Respect the `--- trace:` parameter (default: `full`).
