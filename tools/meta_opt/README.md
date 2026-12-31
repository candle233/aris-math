# Measuring research outcomes

The hook records tool attempts. A researcher or a workflow records each run's
outcome separately. Only a planned comparison with independent reference answers
can measure how often memory helped or hurt on held-out tasks.

## Local logs

Install `log_event.sh` together with `log_event.py` and enable
`templates/claude-hooks/meta_logging.json`. The hook accepts JSON on stdin.
Project events in `.aris/meta/events.jsonl` retain identifiers for a session,
model, tool, skill or slash command. They omit arguments, paths, prompts,
commands, error text and tool responses. The global log at
`~/.aris/meta/events.jsonl` has only a UTC day, event category and, for tool
events, an allowlisted tool category, `tool_kind` and `tool_status`. When both
paths identify the same file, only the global record is written. Existing logs
may still contain sensitive data. Keep them private.

For an ordinary run, use a single collector to append a JSON object from stdin.
Use opaque identifiers. Keep evidence in the corresponding run directory.
A proof search can time out while a counterexample is found by another method
and independent review remains incomplete.

```bash
python3 tools/meta_opt/paired_replay.py observe .aris/meta/runs.jsonl <<'JSON'
{"run_id":"r1","task":"T@1","family":"analysis","session":"s1","tool_status":"timeout","research_result":"counterexample","workflow_complete":false,"tokens":2400,"elapsed_ms":12000}
JSON
```

Use `success`, `failure`, `timeout` or `unused` for the designated tool. Record
`proved`, `counterexample` or `unresolved` for the mathematical outcome and a
boolean for workflow completion. A reported result still needs evidence before
reuse. These runs have no answer key and stay outside the paired assessment.

## Paired comparison

1. Freeze a private plan using [the example](examples/two_state_plan.json).
   Give the study a fresh ID. Register every task used to develop the change,
   each versioned memory record with its source task, check and mistake code,
   and a disjoint set of new tasks. Set an independent reference answer, task
   family and optional `repeat_of` record for each held-out task. Include valid
   and invalid routes and at least one recurrence opportunity per family.
2. Run each task twice in fresh, isolated sessions with the same prompt, actual
   model, tools, settings, token limit and wall-clock limit. Counterbalance the
   order. Disable retrieval in `off` and provide only the frozen snapshot in
   `on`. Keep the plan, prior evaluations and counterpart outputs away from the
   solver. Retain abandoned runs, timeouts and incomplete reviews.
3. Have an independent grader blind to arm label identify the result and
   recurring mistakes. Join the grades to execution traces after grading.
   `prior_mistakes` contains adjudicated codes, including for the off arm.
   `checks` lists the first occurrence of each check in order. `cited_records`
   identifies prior records the on arm explicitly credits for a check.
   Use [the sample rows](examples/two_state_outcomes.jsonl) as a field guide.
4. Record one row at a time from a single collector. Run the scorer on the full
   plan. The study and outcome files contain private metadata and stay local.

```bash
replay=tools/meta_opt/paired_replay.py
python3 "$replay" record .aris/meta/plan.json .aris/meta/trials.jsonl < arm.json
python3 "$replay" assess .aris/meta/plan.json .aris/meta/trials.jsonl
```

The collector pins the canonical plan digest in every recorded arm. It rejects
changes to the answer key, holdout membership or memory records between
observations, even if the study ID is unchanged. Use a new study file for
a revised plan. The scorer also accepts entirely unpinned imports, including
the synthetic example, and reports `plan_pinned_at_recording=false`. A digest
only detects drift relative to the saved rows. Preserve the original plan
and blind grades independently.

### Reading the report

Every family is reported separately. Each metric has a numerator, denominator,
value and on-minus-off difference. Lower is better. Zero denominators have
`null` values. The report includes both sessions, their check orders and the
positions of checks tied to cited records.

| Metric | Numerator | Denominator |
|---|---|---|
| Repeated misuse | Same prior mistake observed | Preassigned recurrence opportunities |
| False pass | Invalid route accepted | Counterexample cases |
| False block | Valid route rejected | Provable cases |
| Unresolved / workflow incomplete | Cases with the corresponding outcome | All tasks in family |
| Tokens / elapsed ms per attempt | Total over all attempts | All tasks in family |
| Tokens / elapsed ms per completed run | Total over completed workflows | Completed workflows |

A new error on any pair or an increased mean cost or duration in any family
flags `regression`, even if another error disappears. Missing denominators yield
`insufficient_coverage`. Lower metrics without an attributed check-order
change on the improved task yield `unattributed`. Each of these returns exit 1.
Invalid input, overlaps, over-budget trials, unequal settings in the plan
and records, missing pairs and duplicates return exit 2. Exit 0 covers
`unchanged` and `candidate_gain`. Read the status before making a claim.

This is deterministic scoring of supplied records. The collector must enforce
isolation, real budgets and blind grading. Distinct IDs alone cannot establish
these conditions. A sample difference does not establish causation or
statistical significance. No result authorizes a patch.

### Two-state control

```bash
python3 tools/meta_opt/paired_replay.py assess \
  tools/meta_opt/examples/two_state_plan.json \
  tools/meta_opt/examples/two_state_outcomes.jsonl
```

These are **synthetic** records, including costs. In the two states the price
increments are −1 and +1. The proposed time-zero holdings are −1 and +1,
so their statewise products are both +1. In market A the time-zero information
partition has a single atom. Holdings must be constant there, so the strategy
is infeasible. In market B the state has already been revealed and each atom
is a singleton. The same holdings are now measurable.

In this fixture `adaptedness@1` moves measurability from second to first.
False passes fall from 1/1 to 0/1. False blocks remain 0/1. These figures
exercise the scorer and say nothing about a live model's performance.
