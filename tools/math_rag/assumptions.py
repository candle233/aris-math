"""Conservative checks over extracted premises. No rule certifies a theorem."""

from __future__ import annotations

from typing import Any

from .schema import EXCLUSIVE_PREDICATE_PAIRS, PREDICATE_PATTERNS, condition_name

# Only positive, explicitly aligned facts can use these one-way rules.
_IMPLIES = {
    "uniform_convergence": {"pointwise_convergence"},
    "strict_local_martingale": {"local_martingale"},
    "strongly_convex": {"strictly_convex", "convex"},
    "strictly_convex": {"convex"},
}
_EXCLUDES: dict[str, set[str]] = {}
for a, b in EXCLUSIVE_PREDICATE_PAIRS:
    _EXCLUDES.setdefault(a, set()).add(b)
    _EXCLUDES.setdefault(b, set()).add(a)
_PREDICATES = {key for key, _ in PREDICATE_PATTERNS}
_BINDINGS = ("subject", "scope", "limit")


def _facts(context: dict[str, Any]) -> list[dict[str, Any]]:
    facts = []
    for key, entry in context.items():
        for item in entry if isinstance(entry, list) else [entry]:
            name = str(key).strip().lower()
            detail = item if isinstance(item, dict) else {}
            value = str(detail.get("status", item)).strip().lower()
            if value in ("satisfied", "true", "yes", "proved", "holds", "已满足"):
                status = True
            elif value in ("unsatisfied", "false", "no", "violated", "fails", "未满足", "不满足"):
                status = False
            elif value in _PREDICATES and name in (
                "time_domain", "time", "space", "dimension", "domain", "market", "horizon", "transaction_cost",
            ):
                # Legacy domain field, e.g. time_domain="continuous_time".
                name, status = value, True
            else:
                status = None
            facts.append({
                "name": name, "status": status, "structured": isinstance(item, dict),
                "subject": detail.get("subject", detail.get("object")),
                "scope": detail.get("scope", detail.get("domain")), "limit": detail.get("limit"),
            })
    return facts


def _aligned(req: dict[str, Any], fact: dict[str, Any], *, implication: bool, multiple: bool) -> bool:
    if implication:
        if not req["subject"] or not req["scope"]:
            return False
        if req["predicate"] == "pointwise_convergence" and not req["limit"]:
            return False
    if multiple and not req["subject"]:
        return False
    if fact["structured"] or implication:
        return all(req[k] == fact[k] for k in _BINDINGS)
    # Scalar legacy facts still work for a single direct, unscoped hypothesis.
    return not (multiple or req["scope"] or req["limit"])


def match_conditions(conditions: list[dict[str, Any]], context: dict[str, Any]) -> dict[str, Any]:
    facts = _facts(context)
    premises = [c for c in conditions if c["role"] == "premise" and not c["ambiguous"]]
    conclusions = {condition_name(c) for c in conditions if c["role"] == "conclusion"}
    conflicts, inferred = [], []
    satisfied, missing, manual = set(), set(), set()
    for item in conditions:
        if item["ambiguous"] and item["role"] != "conclusion":
            manual.add(f"Review polarity, scope or premise boundary at offset {item['start']}: {item['text']}")
    for req in premises:
        name = condition_name(req)
        pred = req["predicate"]
        positive = req["polarity"] == "positive"
        multiple = pred not in ("discrete_time", "continuous_time") and sum(
            c["predicate"] == pred for c in premises
        ) > 1
        matched = False
        unaligned = False
        for fact in facts:
            key = fact["name"]
            status = fact["status"]
            if status is None:
                continue
            implied = status and pred in _IMPLIES.get(key, ())
            if key == pred or key == "not_" + pred:
                truth = status if key == pred else not status
                kind = "explicitly_unsatisfied"
            elif status and key in _EXCLUDES.get(pred, ()):
                truth = False
                kind = "domain_conflict"
            elif implied:
                truth = True
                kind = "implied_conflict"
            else:
                continue
            if not _aligned(req, fact, implication=implied, multiple=multiple):
                unaligned = True
                continue
            if truth != positive:
                conflicts.append({
                    "predicate": name, "kind": kind, "start": req["start"],
                    "reason": f"Required '{name}' conflicts with '{key}' set to {status}.",
                })
            else:
                matched = True
                if implied:
                    inferred.append({"from": key, "to": name, **{k: req[k] for k in _BINDINGS}})
        if matched:
            satisfied.add(name)
        elif not any(c["start"] == req["start"] for c in conflicts):
            missing.add(name)
            if unaligned:
                manual.add(f"Confirm the subject, scope and any limit of '{name}' at offset {req['start']}.")
    # Explicitly open side conditions remain visible, except conclusion-only predicates.
    required = {condition_name(c) for c in premises}
    missing.update(f["name"] for f in facts if f["status"] is None and f["name"] not in conclusions - required)
    rivals = {f["name"] for f in facts if f["status"] and f["name"] in _EXCLUDES}
    return {
        "satisfied": sorted(satisfied - missing - {c["predicate"] for c in conflicts}),
        "conflicts": conflicts, "missing_obligations": sorted(missing), "inferences": inferred,
        "manual_checks": sorted(manual), "active_rivals": sorted(rivals),
    }
