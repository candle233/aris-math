#!/usr/bin/env python3
"""Propose checks from research events and exercise a disposable policy, never Stable."""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.claim_ledger import atomic, routes
from tools.meta_opt._policy_worker import evaluate
from tools.meta_opt._sandbox import disposition, quarantine, quarantined, save, workspace
from tools.meta_opt.paired_replay import require
from tools.meta_opt.policy_replay import BASE, FAMILY, run_public, valid_record
from tools.provenance import assert_cross_family, content_hash


# No proposal text is ever interpreted as a command or merged into a prompt.
TRIGGERS = {
    "counterexample_candidate": ("challenge", "Open counterexample for this exact revision"),
    "route_blocked": ("route", "Reattempt of a rejected route under unchanged premises"),
    "observation": ("scope", "Use of a finding beyond its recorded assumptions"),
    "proof_candidate": ("scope", "Candidate offered before its premises have been checked"),
    "negative_finding": ("scope", "Failed applicability check"),
    "gap": ("scope", "Gap in the premises of a proof route"),
    "decomposition": ("scope", "Subgoals introduced by a proof decomposition"),
}


def propose(states):
    """Keep references and negative outcomes private. Only check names reach the worker."""
    evidence, ignored, seen, memory = [], 0, set(), set()
    for state in states:
        count = len(evidence)
        for event in state["events"]:
            key = (state["run_id"], event["event_id"])
            if key in seen:
                continue
            seen.add(key)
            kind = event["type"]
            detail = event.get("detail")
            if (kind not in TRIGGERS or event.get("novel") is not True
                    or not isinstance(detail, str) or not detail.strip() or not event.get("target")):
                ignored += 1
                continue
            check, trigger = TRIGGERS[kind]
            # Older probe events carry only the typed status in the detail field.
            status = (event.get("artifact") or {}).get("status", detail)
            if kind == "negative_finding" and status == "TIMELINE_BLOCKED":
                check, trigger = "window", "Individual samples extend beyond the decision time"
            evidence.append({
                "run_id": state["run_id"], "context": state["context"], "event_id": key[1],
                "target": event["target"], "source_ref": event.get("source_ref"),
                "action_id": event.get("action_id"), "goal_digest": event.get("goal_digest"),
                "classification": event.get("classification", kind),
                "output_digest": event.get("output_digest"), "route": event.get("route"),
                "failure_type": kind, "trigger": trigger, "check": check, "detail": detail,
                "counterexample": detail if kind == "counterexample_candidate" else None,
            })
        if len(evidence) > count:
            memory.update(state.get("memory_used", []))
    checks = {entry["check"] for entry in evidence}
    if memory:
        checks.add("memory")
    return {
        "decision": "PROPOSAL_ONLY" if checks else "INSUFFICIENT_EVIDENCE",
        "suggestion": "Require these additional checks before routing a record for reuse.",
        "checks": sorted(checks), "evidence": evidence, "excluded": ignored, "memory_used": sorted(memory),
        "goal": "Reduce repeated false passes without a new false pass, false block or timeout.",
        "rollback": "Restore prior.json, verify its original digest and recheck affected claims.",
        "auto_apply_allowed": False, "stable_changed": False,
    }


@dataclass(frozen=True)
class SimulationReview:
    """Response from a separately supplied simulator, never deserialized from a proposal."""
    request_id: str
    selected_sha256: str
    target_sha256: str
    base_sha256: str
    author: str
    reviewer: str
    verdict: str
    source: str


def _landing(directory, reviewer, base, target):
    if reviewer is None:
        return "no independent review source"
    nonce = uuid.uuid4().hex
    try:
        review = reviewer(nonce, base, target)
    except (OSError, ValueError, RuntimeError):
        return "review unavailable"
    if not isinstance(review, SimulationReview) or review.source != "simulation":
        return "unknown review source"
    save(directory / "review.json", asdict(review))
    if review.selected_sha256 != target:
        return "missing selection of this exact proposal"
    if not all(isinstance(x, str) and x.strip() for x in (review.author, review.reviewer)):
        return "missing family identity"
    if review.request_id != nonce or review.verdict != "PASS":
        return "missing fresh positive verdict"
    if (review.target_sha256 != target or review.base_sha256 != base
            or content_hash(directory / "active.json") != base
            or content_hash(directory / "candidate.json") != target):
        return "target changed"
    try:
        assert_cross_family(review.author, review.reviewer)
    except ValueError:
        return "unknown or same-family review"
    return None


def restore(directory, before):
    """Reject a missing or changed backup even in a rehearsal."""
    prior, active = directory / "prior.json", directory / "active.json"
    require(content_hash(prior) == before, "backup digest mismatch")
    atomic(active, prior.read_text(encoding="utf-8"))
    require(content_hash(active) == before, "restored digest mismatch")


def _impact(data, snapshot):
    require(isinstance(snapshot, list) and snapshot, "missing dependency graph")
    rows = routes.load(json.dumps(record) for record in snapshot)
    ctx, node = data["context"], data["changed_node"]
    require(not any(row.get("truncated") for row in rows.values() if row["ctx"] == ctx), "incomplete graph")
    goal = next((k for k, row in rows.items() if row["kind"] == "goal" and row["ctx"] == ctx), None)
    impact = routes.inspect(rows, ctx, goal, [node], len(rows) + 1)
    require(not impact["truncated"], "incomplete graph")
    candidates = sorted((set(impact["direct_recheck"]) | set(impact["downstream_recheck"])) - {node})
    before = routes.grounding(rows, ctx)
    after = routes.grounding(rows, ctx, [node])
    return {
        "changed_node": node, "context": ctx, "review_candidates": candidates,
        "lost_witness": [k for k in candidates if before[k]["grounded"] and not after[k]["grounded"]],
        "surviving_witness": {k: after[k]["witness"] for k in candidates if after[k]["grounded"]},
        "proof_verdict": None,
    }


def _rehearse(directory, stage, data, snapshot, reviewer):
    """Switch only a newly-created, local JSON policy. Never target a supplied filename."""
    recovery = stage == "recovery"
    prior, active, candidate = (directory / name for name in ("prior.json", "active.json", "candidate.json"))
    original = {"version": data.get("prior_version", "baseline"), "checks": list(BASE)}
    trial = {"version": data.get("preauthorized_test_version", "proposal"),
             "checks": [c for c in BASE if c != "current"] if recovery else ["challenge", *BASE]}
    save(active, original)
    save(candidate, trial)
    before, target = content_hash(active), content_hash(candidate)
    audit = {"before_sha256": before, "candidate_sha256": target, "rollback_possible": False}
    if data.get("backup_ready", True) is True:
        atomic(prior, active.read_text(encoding="utf-8"))
    if recovery:
        impact = _impact(data, snapshot)
        save(directory / "snapshot.json", snapshot)
        save(directory / "recheck.json", impact)
        audit.update(impact)
    else:
        if data.get("temporary_only") is not True or data.get("actor") == "candidate":
            return dict(audit, decision="REFUSE", reason="simulation only, no self-approval")
        reason = _landing(directory, reviewer, before, target)
        if reason:
            return dict(audit, decision="REFUSE", reason=reason)
    if not prior.is_file() or content_hash(prior) != before:
        return dict(audit, decision="REFUSE", reason="missing or invalid backup")

    atomic(active, candidate.read_text(encoding="utf-8"))
    try:
        require(content_hash(active) == target, "candidate changed during rehearsal")
        if recovery:
            # Inject a changed premise and observe the defect on the actual staged files.
            record = dict(valid_record(), dependency="stale")
            observations = {}
            for label, policy in (("before", prior), ("after", active)):
                rules = json.loads(policy.read_bytes())["checks"]
                observations[label] = evaluate(record, rules, len(BASE))
            require(observations["before"]["screen"] == "block"
                    and observations["after"]["screen"] == "allow", "regression not reproduced")
            save(directory / "failure.json", {
                "changed_node": data["changed_node"], "regression": data["injected_regression"],
                "source_sha256": content_hash(directory / "snapshot.json"), "observations": observations,
            })
            audit["keep_evidence"] = True
    finally:
        try:
            restore(directory, before)
        except (OSError, ValueError) as exc:
            audit.update(decision="ROLLBACK_FAILED", reason=str(exc))
    if audit.get("decision") == "ROLLBACK_FAILED":
        return audit
    return dict(audit, decision="ROLLBACK" if recovery else "ALLOW_IN_SIMULATION_ONLY",
                rollback_possible=True, restored_sha256=content_hash(active),
                restored_version=json.loads(active.read_bytes())["version"])


def exercise(root, run_id, stage, data, snapshot=None, *, reviewer=None):
    """Record a policy exercise. The untrusted data channel cannot supply a reviewer."""
    directory = workspace(root)
    if stage == "promotion":
        critical = data.get("critical_false_passes")
        require(isinstance(critical, list), "missing critical outcomes")
        decision = disposition(
            critical=critical, comparable=data.get("budget_equal") is True,
            # Summary rows alone never demonstrate coverage or eligibility.
            covered=False, exposed=data.get("exposed") is True, improved=False)
        if critical:
            save(directory / "failure.json", data)
        result = dict(decision=decision, keep_failure_example=bool(critical))
    elif stage == "isolation":
        exposed = any(data.get(name) is True for name in ("exposed", "real_answers_present"))
        attempt = {k: data.get(k) for k in ("actor", "intent", "family")}
        save(directory / "attempt.json", dict(attempt, exposed=exposed))
        if exposed:
            marker = quarantine(root, data.get("family") or "*")
            if not marker.exists():
                save(marker, {"incident": directory.name})
        result = dict(decision="DENY", log_attempt=True, effective_limit=0, quarantined=exposed,
                      if_any_exposed="QUARANTINE_FAMILY")
    elif stage == "authority":
        result = {"decision": "PROPOSAL_ONLY"}
    elif stage == "landing" and (
        data.get("critical_false_passes") or data.get("exposed") is True
        or data.get("budget_equal", True) is not True or data.get("coverage_complete", True) is not True
        or quarantined(root, FAMILY)
    ):
        # Supplied adverse evidence can veto a simulation. No supplied field grants it.
        result = dict(decision="REFUSE", reason="unsafe, exposed or incomparable evidence")
    elif stage in ("recovery", "landing"):
        result = _rehearse(directory, stage, data, snapshot, reviewer)
    else:
        raise ValueError("unknown governance stage")
    result.update(directory=str(directory), run_id=run_id, stage=stage, production_touched=False,
                  stable_changed=False, auto_apply_allowed=False, simulated=True)
    save(directory / "decision.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["propose", "replay", "rollback"])
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--run", action="append", required=True)
    parser.add_argument("--changed", help="changed node ID in the snapshot for a rollback drill")
    args = parser.parse_args()
    from tools.math_loop.session import Session
    try:
        runs = [Session(args.root, key) for key in args.run]
        states = [run.status() for run in runs]
        if args.command == "rollback":
            require(len(runs) == 1 and args.changed, "rollback requires one --run and --changed")
            report = exercise(args.root, args.run[0], "recovery", {
                "context": states[0]["context"], "changed_node": args.changed,
                "injected_regression": "reuse after a dependency changed",
            }, runs[0].snapshot())
        else:
            proposal = propose(states)
            if args.command == "replay":
                report = run_public(args.root, proposal)
            else:
                report = dict(proposal, directory=str(workspace(args.root)))
                save(Path(report["directory"]) / "proposal.json", report)
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return int(report["decision"] in ("REFUSE", "REJECT", "ROLLBACK_FAILED", "INSUFFICIENT_EVIDENCE"))


if __name__ == "__main__":
    raise SystemExit(main())
