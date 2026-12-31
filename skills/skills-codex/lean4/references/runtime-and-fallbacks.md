# Lean 4 Runtime, Cross-Host Fallbacks, and Contributing Reference

This reference preserves extended cross-host notes, command-selector guidance, type class idioms, and `lean4-contribute` rules split out from `SKILL.md` to stay within Antigravity's 24 KB skill loading limit without losing any upstream instructions.

## Which Command?

| Situation | Command | Workflow File |
|-----------|---------|---------------|
| Draft a Lean skeleton (skeleton by default) | `/lean4:draft` | [draft.md](../commands/draft.md) |
| Draft + prove interactively | `/lean4:formalize` | [formalize.md](../commands/formalize.md) |
| Filling sorries (interactive) | `/lean4:prove` | [prove.md](../commands/prove.md) |
| Filling sorries (unattended) | `/lean4:autoprove` | [autoprove.md](../commands/autoprove.md) |
| Searching for a counterexample to refute a claim | `/lean4:disprove` | [disprove.md](../commands/disprove.md) |
| Save point (per-file + project build, best-effort axiom scan, commit) | `/lean4:checkpoint` | [checkpoint.md](../commands/checkpoint.md) |
| Quality check (read-only) | `/lean4:review` | [review.md](../commands/review.md) |
| Simplify proof strategies (mathlib leverage, helpers) | `/lean4:refactor` | [refactor.md](../commands/refactor.md) |
| Optimizing compiled proofs | `/lean4:golf` | [golf.md](../commands/golf.md) |
| New to this project / exploring | `/lean4:learn --mode=repo` | [learn.md](../commands/learn.md) |
| Navigating mathlib for a topic | `/lean4:learn --mode=mathlib` | [learn.md](../commands/learn.md) |
| Something not working | `/lean4:diagnose` | [diagnose.md](../commands/diagnose.md) |
| Formalize + prove end-to-end (unattended) | `/lean4:autoformalize --source=... --claim-select=first --out=...` | [autoformalize.md](../commands/autoformalize.md) |

## Command Argument Parser

This plugin ships a host-agnostic parser (`lib/command_args/`, CLI entry `lib/scripts/parse_command_args.py`) covering the parser-decidable startup rules of the parameter-heavy commands (`draft`, `learn`, `formalize`, `autoformalize`, `prove`, `autoprove`, `disprove`, `checkpoint`, `review`). In Antigravity (without a `UserPromptSubmit` hook), follow the shared [command-invocation.md](command-invocation.md) contract or invoke:

```bash
python3 "$LEAN4_ROOT/lib/scripts/parse_command_args.py" <command> -- <args>
```

Commands always announce resolved inputs, reject invalid startup configs before doing work, and treat wall-clock budgets like `--max-total-runtime` as best-effort.

## Supported Helper Wrappers (`bin/lean4-skills-*`)

All 21 wrappers live in `$LEAN4_ROOT/bin/` (where `LEAN4_ROOT="$ARIS_REPO/tools/lean4"` resolved from `.aris/installed-skills-codex.txt`):

- `lean4-skills-analyze-let-usage`
- `lean4-skills-check-axioms-inline`
- `lean4-skills-checkpoint-mathlib-roots`
- `lean4-skills-cycle-tracker`
- `lean4-skills-disprove-artifact-txn`
- `lean4-skills-disprove-emit-artifact`
- `lean4-skills-disprove-method-probe`
- `lean4-skills-disprove-target-profile`
- `lean4-skills-disprove-target-resolve`
- `lean4-skills-file-baseline`
- `lean4-skills-find-exact-candidates`
- `lean4-skills-find-golfable`
- `lean4-skills-find-usages`
- `lean4-skills-preflight`
- `lean4-skills-project-context`
- `lean4-skills-run-persist`
- `lean4-skills-run-store`
- `lean4-skills-search-mathlib`
- `lean4-skills-smart-search`
- `lean4-skills-sorry-analyzer`
- `lean4-skills-validate-review-output`

Invocation rules:
- Invoke via Bash (Git Bash on Windows): `bash "$LEAN4_ROOT/bin/lean4-skills-<name>" <args>`
- Or invoke Python scripts directly: `python3 "$LEAN4_ROOT/lib/scripts/<script>.py" <args>`
- **Report-only calls**: add `--report-only` to `lean4-skills-sorry-analyzer` and `lean4-skills-check-axioms-inline` (suppresses exit 1 on findings; real errors still exit 1; do not use in gate commands like `/lean4:checkpoint`).
- **Keep stderr visible** for Lean script invocations (never redirect stderr to `/dev/null` or `$null`).

## Operating Profile Details

- **full (all capabilities):** MCP (`lean4_lsp`) + subagents (`sorry-filler-deep`, `proof-repair`, `proof-golfer`, `axiom-eliminator`) + workflow docs. Full workflow with live goal inspection, tactic testing, and parallel subagent dispatch (requires disjoint owned-file sets per agent, or separate worktrees). Subagents receive pre-collected MCP context per [cycle-engine.md](cycle-engine.md#pre-flight-context-for-subagent-dispatch).
- **mcp_main_only (MCP available, no subagent dispatch):** Run all proof work directly in-thread.
- **scripts_only (no MCP, no subagents):** Use helper scripts for search (`lean4-skills-smart-search`) and `lake env lean` / `lake build` for file-level validation. No live goal inspection, no `lean_multi_attempt`, no line-level diagnostics.
- **review_only:** Read proof state and assess quality; no edits, no commits, no subagent dispatch.

## Type Class Patterns

```lean
-- Local instance for this proof block: plain `have`/`let` already register a
-- class-typed local for synthesis in Lean 4
have : MeasurableSpace Ω := inferInstance
let inst : Fintype α := ⟨...⟩   -- `let` when the VALUE must stay visible (data)

-- Scoped instances (affects current section)
open scoped Topology MeasureTheory
```

**`haveI` / `letI` rule (Lean 4):** `have` and `let` register local instances themselves; `haveI`/`letI` differ only by inlining the value into the term. In a tactic proof of a proposition that inlining has no effect (proof irrelevance), so Mathlib's `haveI`/`letI` linter flags them. Reserve `letI` for definitions where the instance value must be inlined into data. Order matters: provide outer structures before inner ones.

`omit [Inst] in` removes an unused section instance from the following declaration and must be placed **before the declaration docstring**:

```lean
variable {α : Type*} [MeasurableSpace α]

omit [MeasurableSpace α] in
/-- doc -/
theorem foo : True := trivial
```

See [domain-patterns.md](domain-patterns.md#pattern-7-managing-section-variables-with-omit).

## Contributing (`lean4-contribute` plugin)

If the user hits a clear `lean4-skills` plugin bug, workflow gap, or reusable insight (not ordinary Lean/mathlib/user-proof problems), you may offer once per session at a natural stopping point (never mid-proof):

> "If you want, install the `lean4-contribute` plugin and I can draft that report for you here."

See https://github.com/cameronfreer/lean4-skills/blob/main/plugins/lean4-contribute/README.md#installation.
