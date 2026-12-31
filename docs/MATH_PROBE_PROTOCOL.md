# ARIS-Math General Probe Protocol (v1)

`tools/math_loop/` separates the deterministic SQLite state machine from problem-specific computation via **Probe Protocol v1** (`tools/math_loop/probes/`).

The legacy single-family scalar oscillatory solver (`tools/math_loop/examples/oscillation_quadratic.py`, shimmed via `calculus.py` / `_quadratic.py`) is retained purely as a reference example and regression fixture. For real mathematical research (convex/nonsmooth optimization, stochastic control, measure theory, operator learning, formalization), drive `math_loop` with the [automatic runner](MATH_AUTO.md), a stdio host or `dispatch`/`observe` plus pluggable probes.

---

## 1. Epistemic & Isolation Invariants

Every probe (built-in or custom) MUST satisfy:

1. **Zero Auto-Approval**: Output JSON MUST contain `"proof_verdict": null` and `"semantic_review": "PENDING"`. Even a Lean 4 typecheck success is only a compiler + axiom receipt pending independent semantic alignment review.
2. **Subprocess Isolation**: Executed via `tools.math_loop.observations.Probe` in a fresh `tempfile.TemporaryDirectory` with stripped environment variables and a hard wall-clock timeout.
3. **Cryptographic Input & Script Binding**: Every probe echoes `goal`, `context`, `input_sha256` (canonical JSON SHA-256 of the input file), and `script_sha256` (SHA-256 of the probe script). `observations.classify()` rejects any mismatched or tampered output.
4. **No Arbitrary `eval`/`exec`**: Built-in probes parse mathematical expressions via strict AST whitelists (`protocol.py` / restricted `sympy_parser`).
5. **Typed Exit Codes**:
   - `0`: Completed computation (`observations.POSITIVE`) or a typed unresolved condition (`observations.UNRESOLVED`).
   - `1`: Scientific negative finding / counterexample / mismatch / Lean error (status MUST be in `observations.NEGATIVE`). Recorded as `classification = "negative_finding"` with `tool_status = "success"`.
   - `2`: `INPUT_ERROR` (malformed spec or missing optional dependency such as `sympy` or `lean`). Never misclassified as a mathematical refutation.

---

## 2. Built-in Probes

List available probes via CLI:

```bash
python tools/aris_math.py --run _ probes
```

| Probe | Actions | Optional Dependencies | Positive Statuses | Negative Statuses |
|---|---|---|---|---|
| `sympy` | `identity`, `derivative`, `limit`, `series` | `sympy` | `SYMBOLIC_IDENTITY_HOLDS`, `SYMBOLIC_DERIVATIVE_VERIFIED`, `SYMBOLIC_LIMIT_VERIFIED`, `SYMBOLIC_SIMPLIFIED` | `SYMBOLIC_IDENTITY_FAILED`, `SYMBOLIC_DERIVATIVE_MISMATCH`, `SYMBOLIC_LIMIT_MISMATCH`, `SYMBOLIC_COUNTEREXAMPLE_FOUND` |
| `numeric` | `counterexample_search`, `convexity_check`, `kkt_check` | Pure Python stdlib (`scipy` optional for Nelder-Mead refinement) | `NO_COUNTEREXAMPLE_IN_BUDGET`, `NUMERIC_KKT_CONSISTENT` | `COUNTEREXAMPLE_WITNESS_FOUND`, `NUMERIC_KKT_VIOLATED` |
| `lean4` | `typecheck` | `lean` or `lake` | `LEAN_TYPECHECK_PASSED` | `LEAN_TYPECHECK_FAILED`, `LEAN_SORRY_DETECTED`, `LEAN_DISALLOWED_AXIOM` |

---

## Reading symbolic results

Without an expected value, a derivative or limit may return `SYMBOLIC_DERIVATIVE_COMPUTED` or
`SYMBOLIC_LIMIT_COMPUTED`. These statuses only record the computation. A remaining domain condition
or an indeterminate limit produces `SYMBOLIC_DOMAIN_UNRESOLVED` or `SYMBOLIC_LIMIT_UNRESOLVED`
with a successful process exit and a research `gap`. The identity and derivative probes inspect
common domain restrictions before simplification. This conservative check does not establish
all possible domains or differentiability conditions. Inspect the original formula and hypotheses.
A numerical witness triggers an exact recheck before further derivation.

## 3. Input / Output Examples

### Start a General Math Run (No Oscillation Grammar Required)

```bash
python tools/aris_math.py --run opt1 start \
  --question "Check strong convexity and KKT optimality for f(x,y) = x^2 + 2*y^2 subject to x + y >= 1." \
  --context-id Opt@1 --context-name "convex optimization" \
  --assumption "x, y in R" --assumption "x + y >= 1"
```

### Run a Built-in Probe

```bash
python tools/aris_math.py --run opt1 probe sympy derivative deriv_spec.json
python tools/aris_math.py --run opt1 probe numeric counterexample_search cex_spec.json
python tools/aris_math.py --run opt1 probe lean4 typecheck lean_spec.json --timeout 90
```

#### `sympy` (`identity`) Input Example
```json
{
  "context": "Opt@1",
  "goal": "T@1",
  "params": {
    "symbols": {"x": {"real": true, "positive": true}},
    "lhs": "sin(x)^2 + cos(x)^2",
    "rhs": "1"
  }
}
```

#### `numeric` (`counterexample_search`) Input Example
```json
{
  "context": "Opt@1",
  "goal": "T@1",
  "params": {
    "variables": {"x": [-2.0, 2.0], "y": [-2.0, 2.0]},
    "constraints": [{"lhs": "x + y", "op": ">=", "rhs": "1"}],
    "claim": {"lhs": "x^2 + y^2", "op": ">=", "rhs": "0.6"},
    "samples": 500,
    "seed": 42
  }
}
```

#### `lean4` (`typecheck`) Input Example
```json
{
  "context": "Opt@1",
  "goal": "T@1",
  "params": {
    "file": "proofs/Lemma1.lean",
    "project_dir": "proofs",
    "target_decl": "lemma_bound",
    "allowed_axioms": ["propext", "Classical.choice", "Quot.sound"]
  }
}
```

---

## 4. Writing a Custom Probe

Import `tools.math_loop.probes.protocol` (`load_probe_input`, `emit_result`, `emit_input_error`, `file_sha256`), accept `<action> <input.json>` on `sys.argv`, validate inputs strictly, and run via:

```bash
python tools/aris_math.py --run opt1 probe path/to/my_probe.py my_action input.json
```
