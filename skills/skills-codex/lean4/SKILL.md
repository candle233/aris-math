---
name: lean4
description: "Use when editing .lean files, debugging Lean 4 builds (type mismatch, sorry, failed to synthesize instance, axiom warnings, lake build errors), searching mathlib for lemmas, working on a local Lean proof step, finding a counterexample to, refuting, or disproving a Lean statement, or learning Lean 4 concepts. Also trigger when the user asks for help with Lean 4, mathlib, or lakefile. Do NOT trigger for Coq/Rocq, Agda, Isabelle, HOL4, Mizar, Idris, Megalodon, or other non-Lean theorem provers."
argument-hint: "[command-or-lean-file]"
license: MIT
---

# Lean 4 Theorem Proving

Use this skill whenever you're editing Lean 4 proofs, debugging Lean builds, formalizing mathematics in Lean, or learning Lean 4 concepts. It prioritizes LSP-based inspection and mathlib search, with scripted primitives for sorry analysis, axiom checking, and error parsing.

## Core Principles

**Search before prove.** Many mathematical facts already exist in mathlib. Search exhaustively before writing tactics.

**Build incrementally.** Lean's type checker is your test suite—if it compiles with no sorries and standard axioms only, the proof is sound.

**Respect scope.** Follow the user's preference: fill one sorry, its transitive dependencies, all sorries in a file, or everything. Ask if unclear.

**Use 100-character line width for Lean files.** Do not wrap lines at 80 characters — Lean and mathlib convention is 100. If a line fits within 100 characters, keep it on one line. See [mathlib-style](references/mathlib-style.md) for breaking strategies when lines exceed 100.

**Mathlib style quick check.** For ordinary mathematical lambdas, write `fun x ↦ ...` (`\mapsto`), not `fun x => ...`. Use `=>` for `match`/`do` branches and metaprogramming callback idioms. Prefer `show P by tac` for tactic proofs; use `show P from term` only for term proofs. See [mathlib-style](references/mathlib-style.md).

**Preserve statements and signatures — they're the file's contract.** Theorem/lemma statements and type signatures are off-limits unless the user explicitly requests changes; changing them can break callers or alter the theorem being proved. If a proof seems to require changing a statement or adding a custom axiom, stop and discuss first because that changes the contract or the proof's trust basis. Exception: within synthesis wrappers (`/lean4:formalize`, `/lean4:autoformalize`), session-generated declarations may be redrafted under the outer-loop statement-safety rules; see cycle-engine.md.

**Docstrings are scoped by workflow.** Existing docstrings are API. The default is **Rule A** — any workflow that mutates existing declarations follows it unless the user explicitly requests docstring changes:

| Mode | May do | Boundary |
|------|--------|----------|
| **A — editing existing declarations** (e.g. `/lean4:prove`, `sorry-filler-deep`, golf, refactor, any agent editing existing decls) | adjust inline comments in proof bodies | never rewrite an existing docstring — explicit user request only |
| **B — review** (`/lean4:review`) | flag weak/missing docstrings and propose replacement text in the report | read-only — never mutates files |
| **C — new-file / new-decl generation** (`/lean4:draft`, `/lean4:formalize`, `/lean4:autoformalize`) | emit module/declaration docstrings on files or declarations it newly creates | existing docstrings stay under Rule A |

Per-command policy lives in each command's doc. The docstring split applies in every project; when the mathlib Template Gate selects the mathlib header, Rule C fills its module-docstring slot — Rule C neither selects nor redefines the [template](references/mathlib-style.md#1-file-header-copyright-module-imports-critical).

## Commands

| Command | Workflow Spec | Purpose |
|---------|---------------|---------|
| `/lean4:draft` | [draft.md](commands/draft.md) | Draft Lean declaration skeletons from informal claims |
| `/lean4:formalize` | [formalize.md](commands/formalize.md) | Interactive formalization — drafting plus guided proving |
| `/lean4:autoformalize` | [autoformalize.md](commands/autoformalize.md) | Autonomous end-to-end formalization from informal sources |
| `/lean4:prove` | [prove.md](commands/prove.md) | Guided cycle-by-cycle theorem proving with explicit checkpoints |
| `/lean4:autoprove` | [autoprove.md](commands/autoprove.md) | Autonomous multi-cycle proving with explicit stop budgets |
| `/lean4:disprove` | [disprove.md](commands/disprove.md) | Guided counterexample search with certified refutation |
| `/lean4:checkpoint` | [checkpoint.md](commands/checkpoint.md) | Save progress with a safe commit checkpoint |
| `/lean4:review` | [review.md](commands/review.md) | Read-only code review of Lean proofs |
| `/lean4:refactor` | [refactor.md](commands/refactor.md) | Leverage mathlib, extract helpers, simplify proof strategies |
| `/lean4:golf` | [golf.md](commands/golf.md) | Improve Lean proofs for directness, clarity, performance, and brevity |
| `/lean4:learn` | [learn.md](commands/learn.md) | Interactive teaching and mathlib exploration |
| `/lean4:diagnose` | [diagnose.md](commands/diagnose.md) | Diagnostics, cleanup, and migration help |

Read the matching `commands/<name>.md` before running any workflow. Follow [command-invocation.md](references/command-invocation.md) for input parsing and announce **Resolved Inputs** before doing work (refuse invalid startup configs). See [runtime-and-fallbacks.md](references/runtime-and-fallbacks.md) for the situation-to-command picker and `parse_command_args.py` usage.

## Typical Workflow

```
┌─ Entry points (pick one) ──────────────────────────────────────────────────────────┐
│ /lean4:draft              Skeleton by default (--mode=attempt for shallow proof)   │
│ /lean4:formalize          Interactive: draft + guided proving                      │
│ /lean4:autoformalize      Autonomous: draft + autonomous proving                   │
└────────────────────────────────────────────────────────────────────────────────────┘
        ↓ (if sorries remain)
/lean4:prove / autoprove    Proof engines (sorry filling, no header edits)
        ↓
/lean4:refactor            Leverage mathlib, extract helpers (optional)
        ↓
/lean4:golf                Improve proofs (optional)
        ↓
/lean4:checkpoint          Save point (per-file + project build)
```

Use `/lean4:learn` at any point to explore repo structure or navigate mathlib. Three entry points: `/lean4:draft` for skeletons, `/lean4:formalize` for interactive synthesis (draft + guided proving), `/lean4:autoformalize` for unattended source-to-proof.

**Refutation branch:** Use `/lean4:disprove <target>` when the goal is to **refute** a statement rather than prove it. Always interactive; runs a 6-phase cycle (Plan → Work → Checkpoint → Review → Accumulate → Continue/Stop) where Phase 1 generates dynamic Step 0 / Step 1 / Step 2 menus seeded by accumulated evidence (Phase 5 — Accumulate — replaces prove's Replan). Each cycle is a widening search pass over the same target. Append-only — it adds a `T_counterexample` theorem alongside the original sorry, never rewrites the original declaration. Requires Python 3.11+ (registry loader). See [disprove-engine.md](references/disprove-engine.md), incl. its [Implementation Status](references/disprove-engine.md#implementation-status) table (deterministic vs model-mediated vs deferred).

**Notes:**
- `/lean4:prove` asks before each cycle; `/lean4:autoprove` loops autonomously with explicit stop budgets
- Both trigger `/lean4:review` at configured intervals (`--review-every`)
- When reviews run (via `--review-every`), they act as gates: review → replan → continue. In prove, replan requires user approval; in autoprove, replan auto-continues
- Review supports `--mode=batch` (default) or `--mode=stuck` (triage); review is always read-only
- `/lean4:autoformalize` wraps draft+autoprove in a single command (source → claims → skeletons → proofs); replaces `autoprove --formalize=auto`
- Proof engines (`prove`/`autoprove`) never modify declaration headers (header fence)
- `/lean4:disprove` reports `REFUTED` only when Lean typechecks the negation; otherwise `WITNESS_UNCERTIFIED` or `INCONCLUSIVE`
- If you hit environment issues, run `/lean4:diagnose` to diagnose

## LSP Tools (Preferred)

Sub-second feedback and search tools (LeanSearch, Loogle, LeanFinder) via Lean LSP MCP:

```
lean_goal(file, line)                           # See exact goal
lean_hover_info(file, line, col)                # Understand types
lean_local_search("keyword")                    # Fast local + mathlib (unlimited)
lean_leanfinder("goal or query")                # Semantic, goal-aware (10/30s)
lean_leansearch("natural language")             # Semantic search (3/30s)
lean_loogle("?a → ?b → _")                      # Type-pattern (unlimited if local mode)
lean_hammer_premise(file, line, col)            # Premise suggestions for simp/aesop/grind (3/30s)
lean_state_search(file, line, col)              # Goal-conditioned lemma search (3/30s)
lean_multi_attempt(file, line, snippets=[...])  # Test multiple tactics
lean_diagnostic_messages(file)                  # Per-file error/warning check
lean_code_actions(file, line)                   # Resolve "Try this" suggestions to edits
```

`lean_run_code` is for isolated scratch experiments, not a substitute for live proof-state inspection via `lean_goal`/`lean_multi_attempt`/`lean_diagnostic_messages`. Prefer live-file tools when the question depends on actual file context.

## Capabilities

| Capability | Required | Check | Fallback |
|-----------|----------|-------|----------|
| Lean / Lake | yes | `lean --version`, `lake --version` | none — run `/lean4:diagnose` |
| Python 3 | yes (scripts) | `python3 --version` or persistent `$LEAN4_PYTHON_BIN` | none for script-dependent operations |
| Helper runtime path | yes (scripts) | trusted Codex `bin_dir`/`scripts_dir`, or persistent `$LEAN4_SCRIPTS` | use the diagnose workflow; stay LSP-only if unresolved |
| Lean LSP MCP | no | try `lean_goal` on any `.lean` file | scripts + `lake env lean` (file-level only) |
| `lean_run_code` | no | try calling it | `lake env lean` on temp file |
| `lean_code_actions` | no | try calling it | manual "Try this" application |
| Subagent dispatch | no | host-dependent | run work in main thread |
| Slash commands | no | host-dependent | follow skill instructions directly |

## Operating Profiles & Codex Bundled Runtime

This is the Codex-native mirror of ARIS's bundled Lean 4 skill (upstream `lean4-skills` v4.12.0, MIT). Under Codex, invoke `$lean4` and name the workflow (`draft`, `formalize`, `autoformalize`, `prove`, `autoprove`, `disprove`, `review`, `refactor`, `golf`, `checkpoint`, `learn`, `diagnose`). For ARIS's A/B/C cross-family statement alignment, research-state handoff, and audit protocol, pair with [`/lean-formalize`](../lean-formalize/SKILL.md).

Resolve `$ARIS_REPO` from `.aris/installed-skills-codex.txt` (never assume helper scripts live inside the user's project):

```bash
if [ -z "${ARIS_REPO:-}" ] && [ -f .aris/installed-skills-codex.txt ]; then
  ARIS_REPO=$(awk -F'\t' '$1=="repo_root"{print $2; exit}' .aris/installed-skills-codex.txt 2>/dev/null) || true
fi
LEAN4_ROOT="${ARIS_REPO:+$ARIS_REPO/tools/lean4}"
```

- **Helper wrappers (`$LEAN4_ROOT/bin/`):** invoke `bash "$LEAN4_ROOT/bin/lean4-skills-<name>" <args>`.
- **Python scripts (`$LEAN4_ROOT/lib/scripts/`):** invoke `python3 "$LEAN4_ROOT/lib/scripts/<script>.py" <args>`.
- **Lean / Lake toolchain:** if `lean` or `lake` is not on shell `PATH`, prepend `~/.elan/bin`.
- **Lean LSP MCP server (optional):** configure `lean-lsp-mcp` (`uvx lean-lsp-mcp`) in your Codex MCP config for `lean_*` LSP tools; otherwise run in `scripts_only` mode.
- **Bundled subagent prompts (`$ARIS_REPO/agents/`):** `sorry-filler-deep.md`, `proof-repair.md`, `proof-golfer.md`, `axiom-eliminator.md`.
- **Safety guardrails:** obey [GUARDRAILS.md](references/GUARDRAILS.md) (block destructive git operations like `git reset --hard`, `git clean -f`, `git push --force`, and never suppress stderr on Lean scripts).

Profiles: **full** (LSP MCP + subagents + workflow docs), **mcp_main_only** (LSP MCP in main thread), **scripts_only** (helper scripts + `lake env lean` / `lake build`), **review_only** (read-only). Details in [runtime-and-fallbacks.md](references/runtime-and-fallbacks.md).

## File Handling Rules

**Scratch-work ladder** (in preference order):
1. Live file + MCP tools (`lean_goal`, `lean_multi_attempt`, `lean_diagnostic_messages`)
2. `lean_run_code` for isolated experiments
3. `/tmp` scratch files only when `lean_run_code` is unavailable and the experiment must not touch the live file
4. Never create scratch files in the repo root

**File inspection:** Use direct file-read and search tools for source files — for example Read/Grep when available, or line-range reads and `rg` in shell. Do not spin up Python scripts, temp files, or `cat` pipelines just to read accessible lines; reserve scripts for real parsing, transformation, or multi-file analysis that direct read/search tools cannot handle cleanly.

**Staging:** Stage only files touched during the current session. Never use `git add -A` or broad glob patterns. Print the exact staged set before committing.

See [sorry-filling.md](references/sorry-filling.md) for the full scratch-work preference order.

## Core Primitives

| Script / Wrapper | Purpose | Output |
|------------------|---------|--------|
| `sorry_analyzer.py` / `lean4-skills-sorry-analyzer` | Find sorries with context | text, json, markdown, summary |
| `check_axioms_inline.sh` / `lean4-skills-check-axioms-inline` | Best-effort axiom scan | text |
| `smart_search.sh` / `lean4-skills-smart-search` | Multi-source mathlib search | text |
| `find_golfable.py` / `lean4-skills-find-golfable` | Detect optimization patterns | JSON |
| `find_usages.sh` / `lean4-skills-find-usages` | Find declaration usages | text |

Add `--report-only` on non-gate discovery calls (`sorry-analyzer`, `check-axioms-inline`); never use `--report-only` in `/lean4:checkpoint`. Always keep stderr visible (no `/dev/null` redirection). Full 21-wrapper list in [runtime-and-fallbacks.md](references/runtime-and-fallbacks.md).

## Automation

`/lean4:prove` and `/lean4:autoprove` handle most tasks:
- **prove** — guided, asks before each cycle. Ideal for interactive sessions.
- **autoprove** — autonomous, loops with explicit stop budgets. Ideal for unattended runs.

Both share the same cycle engine (plan → work → checkpoint → review → replan → continue/stop) and follow the [LSP-first protocol](references/cycle-engine.md#lsp-first-protocol): LSP tools are normative for discovery and search; script fallback only when LSP is unavailable or exhausted. Compiler-guided repair is escalation-only — not the first response to build errors. For complex proofs, they may delegate to internal workflows for deep sorry-filling (with snapshot, rollback, and scope budgets), proof repair, or axiom elimination. You don't invoke these directly.

## Skill-Only Behavior

When editing `.lean` files without invoking a command, the skill runs **one bounded pass**:
- Read the goal or error via `lean_goal`/`lean_diagnostic_messages`
- Search mathlib with up to 2 LSP tools (e.g. `lean_local_search` + `lean_leanfinder`/`lean_leansearch`/`lean_loogle`)
- Try the [Automation Tactics](#automation-tactics) cascade
- Validate with `lean_diagnostic_messages` (no project-gate `lake build` in this mode)
- No looping, no deep escalation, no multi-cycle behavior, no commits
- If one goal resists the pass, follow the Blocked-Goal Triage loop in
  [references/sorry-filling.md](references/sorry-filling.md) before escalating
- End with suggestions:
  > Ask me to run the guided `prove` workflow for cycle-by-cycle help.
  > Ask me to run the autonomous `autoprove` workflow for unattended cycles with stop safeguards.

  (On a host with the plugin's commands installed, those are
  `/lean4:prove` and `/lean4:autoprove`.)

## Quality Gate

A proof is complete when:
- `lake build` passes
- Zero sorries in agreed scope
- Only standard axioms (`propext`, `Classical.choice`, `Quot.sound`)
- No statement changes without permission

Verification ladder: `lean_diagnostic_messages(file)` per-edit → `lake env lean <path/to/File.lean>` file gate (run from project root; checks against built imports only — after a cross-file edit use `lake lean <path/to/File.lean>`, see [File Gate Scope](references/cycle-engine.md#file-gate-scope)) → `lake build` project gate only. See [cycle-engine: Build Target Policy](references/cycle-engine.md#build-target-policy).

## Common Fixes

See [compilation-errors](references/compilation-errors.md) for error-by-error guidance (type mismatch, unknown identifier, failed to synthesize, timeout, etc.).

## Type Class Patterns

Plain `have` and `let` already register local instances in Lean 4 — never use `haveI`/`letI` in `Prop` tactic proofs (reserve `letI` for data definitions). Place `omit [Inst] in` **before** the declaration docstring. Provide outer structures before inner ones. Full examples in [runtime-and-fallbacks.md](references/runtime-and-fallbacks.md) and [domain-patterns.md](references/domain-patterns.md).

## Automation Tactics

Try in order (stop on first success):
`rfl` → `simp` → `ring` → `linarith` → `nlinarith` → `omega` → `exact?` → `apply?` → `grind` → `aesop`

Note: `exact?`/`apply?` query mathlib (slow). `grind` and `aesop` are powerful but may timeout. See [grind-tactic](references/grind-tactic.md) for interactive workflows, annotation strategy, and simproc escalation.

## Troubleshooting

- **Preflight check:** `bash "$LEAN4_ROOT/bin/lean4-skills-preflight" --aris`
- **Cold start / fresh worktree:** prime cache first (`lake cache get` or `lake exe cache get`). If Lean LSP times out on first use, run one `lake build` to bootstrap, then return to the normal verification ladder (`lean_diagnostic_messages` → `lake env lean` → `lake build`). Do **not** symlink `.lake/build` across worktrees.
- If `lean4_lsp` MCP is unavailable, run in `scripts_only` mode or follow [diagnose.md](commands/diagnose.md).

## References

**Cycle Engine:** [cycle-engine](references/cycle-engine.md) — shared prove/autoprove logic (stuck, deep mode, falsification, safety)

**Handoff Contract:** [handoff-contract](references/handoff-contract.md) — `run-contract/v1` dispatch + handoff records and the rerun guard (don't relaunch the same mode on the same `blocker_signature` without new evidence; route to `review --mode=stuck`, `formalize`, or human handoff)

**Run Store:** [run-store](references/run-store.md) — `run-store/v1`, the storage primitive for those records (`lean4-skills-run-store`: immutable manifest, append-only journal, disposable handoff cache; historical evidence, never certification). `prove`/`autoprove --persist` write runs through `lean4-skills-run-persist` per [cycle-engine § Run Persistence](references/cycle-engine.md#run-persistence) (#82B); prior-run reuse: `--prior-run` (#82C) per [cycle-engine § Prior-Run Reuse](references/cycle-engine.md#prior-run-reuse); resume/inspect remain open under #82.

**LSP Tools:** [lean-lsp-server](references/lean-lsp-server.md) (quick start), [lean-lsp-tools-api](references/lean-lsp-tools-api.md) (full API — grep `^##` for tool names)

**Search:** [mathlib-guide](references/mathlib-guide.md) (read when searching for existing lemmas), [lean-phrasebook](references/lean-phrasebook.md) (math→Lean translations)

**Review:** [mathlib-review-taxonomy](references/mathlib-review-taxonomy.md) (what mathlib reviewers ask for — the nine review buckets)

**Errors:** [compilation-errors](references/compilation-errors.md) (read first for any build error), [instance-pollution](references/instance-pollution.md) (typeclass conflicts — grep `## Sub-` for patterns), [compiler-guided-repair](references/compiler-guided-repair.md) (escalation-only repair — not first-pass)

**Tactics:** [tactics-reference](references/tactics-reference.md) (tactic lookup — grep `^### TacticName`), [grind-tactic](references/grind-tactic.md) (SMT-style automation — when simp can't close), [simp-reference](references/simp-reference.md) (mechanism choice, simp normal forms, `@[simp]` hygiene, simproc authoring), [tactic-patterns](references/tactic-patterns.md), [calc-patterns](references/calc-patterns.md)

**Proof Development:** [proof-templates](references/proof-templates.md), [proof-refactoring](references/proof-refactoring.md) (28K — grep by topic), [proof-simplification](references/proof-simplification.md) (strategy-level: mathlib search, congr lemmas, helper extraction), [sorry-filling](references/sorry-filling.md)

**Optimization:** [proof-golfing](references/proof-golfing.md) (includes safety rules, bounded LSP lemma replacement, bulk rewrites, anti-patterns; escalates to axiom-eliminator), [proof-golfing-patterns](references/proof-golfing-patterns.md), [performance-optimization](references/performance-optimization.md) (grep by symptom), [profiling-workflows](references/profiling-workflows.md) (diagnose slow builds/proofs)

**Domain:** [domain-patterns](references/domain-patterns.md) (25K — grep `## Area`), [measure-theory](references/measure-theory.md) (28K), [axiom-elimination](references/axiom-elimination.md)

**Style:** [mathlib-style](references/mathlib-style.md), [verso-docs](references/verso-docs.md) (Verso doc comment roles and fixups)

**Custom Syntax:** [lean4-custom-syntax](references/lean4-custom-syntax.md) (read when building notations, macros, elaborators, or DSLs), [metaprogramming-patterns](references/metaprogramming-patterns.md) (MetaM/TacticM API — composable blocks, elaborators), [scaffold-dsl](references/scaffold-dsl.md) (copy-paste DSL template), [json-patterns](references/json-patterns.md) (json% syntax + ToJson)

**Quality:** [linter-authoring](references/linter-authoring.md) (project-specific linter rules), [ffi-interop](references/ffi-interop.md) (FFI, `@&`, init, symbol linkage)

**Workflows:** [agent-workflows](references/agent-workflows.md), [subagent-workflows](references/subagent-workflows.md), [command-examples](references/command-examples.md), [learn-pathways](references/learn-pathways.md) (intent taxonomy, game tracks, source handling)

**Internals:** [review-hook-schema](references/review-hook-schema.md), [compiler-internals](references/compiler-internals.md) (attributes, specialization, pipeline)
