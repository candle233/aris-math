"""Classical finite Boolean fragment. This module never issues a proof verdict."""
import itertools

BINARY = {"implies", "iff", "xor"}
MANY = {"and", "or", "parity", "exactly_one"}


def variables(expr):
    """Validate simple JSON trees. Quantifiers and open terms need a proof assistant."""
    if not isinstance(expr, list) or not expr or not isinstance(expr[0], str):
        raise ValueError("expected [operator, ...]")
    op, *args = expr
    if op == "atom" and len(args) == 1 and isinstance(args[0], str) and args[0]:
        return {args[0]}
    if op in {"forall", "exists", "eq", "pred", "var", "app"}:
        raise ValueError("outside Boolean fragment; retain the original goal for review")
    if not ((op == "not" and len(args) == 1) or
            (op in BINARY and len(args) == 2) or
            (op in MANY and len(args) >= 2)):
        raise ValueError("unknown operator or wrong arity: " + op)
    return set().union(*(variables(item) for item in args))


def _value(expr, env):
    op, *args = expr
    if op == "atom":
        return env[args[0]]
    v = [_value(arg, env) for arg in args]
    if op == "not": return not v[0]
    if op == "and": return all(v)
    if op == "or": return any(v)
    if op == "implies": return (not v[0]) or v[1]
    if op == "iff": return v[0] == v[1]
    if op == "xor": return v[0] != v[1]
    if op == "parity": return sum(v) % 2 == 1
    if op == "exactly_one": return sum(v) == 1
    raise ValueError(op)


def possible(expr, known):
    """Enumerate completions, never turn missing data into False."""
    names = variables(expr)
    if not isinstance(known, dict) or not set(known) <= names:
        raise ValueError("assignment must only mention the formula's atoms")
    if any(type(v) is not bool for v in known.values()):
        raise ValueError("only true/false allowed; omit unknowns, isolate conflicts")
    missing = sorted(names - set(known))
    if len(missing) > 12:
        raise ValueError("more than 12 free atoms; no enumeration")
    out = set()
    for values in itertools.product([False, True], repeat=len(missing)):
        out.add(_value(expr, {**known, **dict(zip(missing, values))}))
        if len(out) == 2:
            break
    return {"semantics": "classical_boolean_only", "possible": sorted(out),
            "unassigned": missing, "proof_verdict": None}
