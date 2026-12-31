"""Read an exact proof-checker handoff. No verdict writing or network calls."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

if "." in (__package__ or ""):
    from .. import provenance, review_gate
    from ..claim_ledger import routes
else:  # Installed scripts put the ARIS tools directory on sys.path.
    import provenance
    import review_gate
    from claim_ledger import routes


def _digest(value):
    body = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def handoff(context: dict, goal: dict) -> dict:
    """The claim link is assigned after review. Never drop semantic fields."""
    frozen = {
        "schema_version": 1,
        "context": {k: v for k, v in context.items() if k != "run_id"},
        "goal": {k: v for k, v in goal.items() if k not in {"wiki_goal", "run_id"}},
    }
    return dict(frozen, target_sha256=_digest(frozen))


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _timestamp(stamp):
    _require(_text(stamp), "missing review time")
    value = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    _require(value.tzinfo is not None, "review time requires timezone")
    return value


def _inputs(path, audit):
    scope = audit.get("audit_scope")
    inputs = audit.get("audited_input_hashes")
    _require(isinstance(scope, dict) and scope.get("exceptions") == {}
             and isinstance(inputs, dict) and inputs, "missing or incomplete audit coverage")
    required = scope.get("required_inputs")
    _require(isinstance(required, list) and required and all(map(_text, required))
             and set(required) <= inputs.keys(), "missing audited input")
    sources = set()
    for name, expected in inputs.items():
        _require(_text(name), "blank input name")
        source = (path.parent / name).resolve()
        _require(source != path and source.is_file(), "missing or self-referential proof input")
        content = source.read_bytes()
        _require(content.strip() and "sha256:" + hashlib.sha256(content).hexdigest() == expected,
                 "audited input changed: " + name)
        sources.add(source)
    _require(_text(audit.get("trace_path")), "missing review trace")
    trace = (path.parent / audit["trace_path"]).resolve()
    _require(trace.exists() and trace not in sources | {path}, "invalid review trace")
    return sources, trace


def audit_claim(path: Path, audit: dict):
    """Validate a single-claim PROOF_AUDIT on registration and every live read.

    Family labels, scope flags and PASS alone convey no authority. The ledger
    pins the entire artifact and the bytes of each individual route trace.
    """
    details = audit.get("details")
    _require(audit.get("audit_skill") == "proof-checker" and isinstance(details, dict)
             and _text(audit.get("thread_id")) and _text(audit.get("summary"))
             and _text(audit.get("reason_code")) and "reviewer_reasoning" in audit,
             "incomplete proof-checker provenance")
    now = datetime.now(timezone.utc)
    _require(_timestamp(audit.get("generated_at")) <= now, "future review time")
    if "expires_at" in audit:
        _require(_timestamp(audit["expires_at"]) > now, "review expired")
    binding = details.get("math_loop")
    claim = details.get("wiki_claim")
    _require(isinstance(binding, dict) and isinstance(claim, dict), "missing math handoff")
    context, goal = binding.get("context"), binding.get("goal")
    _require(isinstance(context, dict) and isinstance(goal, dict)
             and context.get("kind") == "context" and goal.get("kind") == "goal"
             and all(_text(row.get("id")) and routes.ID.fullmatch(row["id"]) and not row.get("truncated")
                     for row in (context, goal))
             and context["id"] == context.get("ctx") == goal.get("ctx")
             and _text(context.get("logic"))
             and isinstance(context.get("assumptions"), list) and all(map(_text, context["assumptions"]))
             and binding == handoff(context, goal)
             and all(_text(goal.get(k)) and goal[k] == claim.get(k) for k in ("statement", "scope")),
             "invalid proof target, assumptions or context")
    for role in ("executor", "reviewer"):
        model = audit.get(role + "_model")
        family = provenance.model_family(model) if _text(model) else "unknown"
        _require(family not in {"unknown", "deterministic"} and family == audit.get(role + "_family"),
                 "unverified " + role + " model family")
    same = audit["executor_family"] == audit["reviewer_family"]
    _require(audit.get("review_independence") == ("same-family" if same else "cross-family"),
             "inconsistent reviewer independence")
    if not same:
        provenance.assert_cross_family(audit["executor_model"], audit["reviewer_model"])
    verdict = audit.get("verdict")
    issues = details.get("issues")
    _require(verdict in ("PASS", "FAIL", "WARN")
             and type(details.get("theorems_audited")) is int and details["theorems_audited"] == 1
             and isinstance(issues, list) and all(isinstance(row, dict) for row in issues)
             and all(record.get(key, True) is True for record in (audit, details)
                     for key in ("coverage_complete", "review_completed", "review_scope_complete"))
             and all(str(record.get("review_status", "completed")).strip().lower()
                     in review_gate.SUCCESSFUL_REVIEW_STATUSES
                     for record in (audit, details))
             and not any(record.get(key) for record in (audit, details)
                         for key in ("truncated", "omissions", "uncovered_ids", "unverified_imports")),
             "review unavailable or incomplete")
    accepted = audit.get("acceptance_status")
    _require(accepted in ("accepted", "provisional") and (not same or accepted == "provisional"),
             "inconsistent acceptance status")
    if verdict == "PASS":
        _require(audit["reason_code"] == "all_proofs_complete"
                 and all(issue.get("status") in ("resolved", "fixed") for issue in issues),
                 "proof obligations still open")
        outcome = accepted
        _require(claim.get("status") == ("verified" if outcome == "accepted" else "unproven"),
                 "provisional reviews cannot verify")
    elif claim.get("status") == "refuted":
        _require(verdict == "FAIL" and accepted == "accepted" and _text(claim.get("counterexample")),
                 "refutation requires an independently reviewed counterexample")
        outcome = "accepted"
    else:
        _require(claim.get("status") == "unproven", "a rejected proof does not establish falsity")
        outcome = "rejected"
    sources, trace = _inputs(path, audit)
    if claim["status"] != "verified":
        _require(not claim.get("routes"), "open or refuted claim cannot certify a route")
        if claim["status"] == "unproven":
            _require(not claim.get("counterexample"), "a candidate is not a reviewed counterexample")
        items = [claim]
    else:
        items = claim.get("routes")
    _require(isinstance(items, list) and items, "missing reviewed routes")
    for item in items:
        _require(isinstance(item, dict), "invalid route")
        name = item.get("counterexample") if claim["status"] == "refuted" else item.get("trace")
        _require(_text(name), "missing route trace")
        original = (path.parent / name).resolve()
        _require(original not in sources | {path} and
                 (original == trace if trace.is_file() else trace in original.parents),
                 "route trace outside review or reused proof input")
    return claim, {
        "binding_sha256": binding["target_sha256"], "context_sha256": _digest(context),
        "acceptance_status": outcome, "review_independence": audit["review_independence"],
        "reviewed_at": audit["generated_at"], "thread_id": audit["thread_id"],
    }


def check_handoff(report, key, binding):
    """Reject reusing the right audit for the wrong context, scope or version."""
    _require(isinstance(binding, dict) and isinstance(binding.get("context"), dict)
             and isinstance(binding.get("goal"), dict)
             and binding == handoff(binding["context"], binding["goal"]),
             "invalid or altered proof handoff")
    _require(_text(key) and key == report.get("id") and "@" in key
             and report.get("binding_sha256") == binding["target_sha256"],
             "proof-checker handoff missing or target/context differs")
    return report


def review(root: Path, context: dict, goal: dict) -> dict | None:
    """Resolve only an explicitly requested, version-pinned claim under this project."""
    if "wiki_goal" not in goal:
        return None
    if "." in (__package__ or ""):
        from .. import research_wiki
    else:
        import research_wiki
    key = goal["wiki_goal"]
    try:
        _require(_text(key) and "@" in key and _text(goal.get("scope")) and _text(goal.get("statement")),
                 "a versioned Wiki link, exact statement and scope are required")
        return research_wiki.check_claim(Path(root) / "research-wiki", key, scope=goal["scope"],
                                         statement=goal["statement"], audit_target=handoff(context, goal))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, RecursionError) as exc:
        return {"id": key, "reusable": False, "current": "review_required", "reason": str(exc),
                "sources": [], "witness": None, "routes": [], "premises": {}, "counterexamples": [],
                "acceptance_status": "unavailable", "provisional": False, "proof_verdict": None}
