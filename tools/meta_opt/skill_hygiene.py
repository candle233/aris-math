#!/usr/bin/env python3
"""Skill Anti-Bloat Admission Gate & Periodic Corpus Self-Simplification Helper.

Read-only advisory analyzer for `/meta-optimize` (never mutates the skill corpus).
Implements two governance mechanisms:
  1. 6-gate admission check before proposing any new Skill (routes static domain
     rules to `references/*.md` and deterministic checks to Python scripts/MCP).
  2. Periodic self-simplification audit identifying merge, demote-to-reference,
     and archive/retire candidates while protecting core safety/audit gates.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

# Core safety, audit, formalization, and governance skills are never auto-retirement candidates.
PROTECTED_SKILLS: frozenset[str] = frozenset(
    {
        "meta-optimize",
        "meta-apply",
        "aris-analysis",
        "proof-checker",
        "paper-claim-audit",
        "citation-audit",
        "citation-crosscheck",
        "kill-argument",
        "integrity-forensics",
        "experiment-audit",
        "result-to-claim",
        "lean-formalize",
        "lean4",
        "research-wiki",
    }
)

ADMISSION_GATES: tuple[tuple[str, str], ...] = (
    ("recurring_independent_task", "Recurring independent research task backed by observed runs (not a one-off case)."),
    ("independent_io_workflow", "Distinct input, output, and multi-step execution workflow."),
    ("not_solvable_by_reference", "Cannot be solved by adding an on-demand references/*.md file to an existing skill."),
    ("not_solvable_by_script", "Cannot be solved by adding a deterministic Python script, CLI, or MCP tool."),
    ("has_independent_tests", "Defines independent positive, negative, and/or counterexample acceptance cases."),
    ("measurable_quality_or_cost_gain", "Specifies measurable quality improvement or token/latency cost reduction."),
)


def evaluate_new_skill_proposal(proposal: dict[str, Any]) -> dict[str, Any]:
    """Run the 6-gate anti-bloat screen on a proposed new Skill.

    Expected keys (booleans or structured values):
      - name: proposed skill name
      - recurring_independent_task: bool (and optional observed_occurrences >= 2)
      - independent_io_workflow: bool
      - not_solvable_by_reference: bool  (or solvable_by_reference: bool)
      - not_solvable_by_script: bool     (or solvable_by_script: bool)
      - has_independent_tests: bool
      - measurable_quality_or_cost_gain: bool
      - target_parent_skill: optional existing skill if routing to reference/script
    """
    name = str(proposal.get("name") or "").strip() or "unnamed-skill"
    obs = proposal.get("observed_occurrences")
    recurring = bool(proposal.get("recurring_independent_task"))
    if obs is not None and int(obs) < 2:
        recurring = False

    # Allow either positive (`not_solvable_by_*`) or negative (`solvable_by_*`) phrasing
    if "not_solvable_by_reference" in proposal:
        not_ref = bool(proposal["not_solvable_by_reference"])
    elif "solvable_by_reference" in proposal:
        not_ref = not bool(proposal["solvable_by_reference"])
    else:
        not_ref = False

    if "not_solvable_by_script" in proposal:
        not_script = bool(proposal["not_solvable_by_script"])
    elif "solvable_by_script" in proposal:
        not_script = not bool(proposal["solvable_by_script"])
    else:
        not_script = False

    checks: dict[str, bool] = {
        "recurring_independent_task": recurring,
        "independent_io_workflow": bool(proposal.get("independent_io_workflow")),
        "not_solvable_by_reference": not_ref,
        "not_solvable_by_script": not_script,
        "has_independent_tests": bool(proposal.get("has_independent_tests")),
        "measurable_quality_or_cost_gain": bool(proposal.get("measurable_quality_or_cost_gain")),
    }
    failed = [
        {"gate": k, "requirement": desc}
        for k, desc in ADMISSION_GATES
        if not checks[k]
    ]

    parent = str(proposal.get("target_parent_skill") or "").strip() or None
    if not failed:
        decision = "ADMIT_SKILL_PROPOSAL"
        recommended_carrier = "skill"
        next_step = (
            "All 6 anti-bloat gates passed. Draft minimal SKILL.md + independent tests, "
            "run cross-model review, and stage for human `/meta-apply`."
        )
    elif not checks["not_solvable_by_reference"]:
        decision = "ROUTE_TO_REFERENCE"
        recommended_carrier = "reference"
        target_hint = f"under `{parent}/references/`" if parent else "under the closest existing skill's `references/`"
        next_step = f"Do NOT mint a new skill. Add an on-demand Markdown reference {target_hint} (Progressive Disclosure)."
    elif not checks["not_solvable_by_script"]:
        decision = "ROUTE_TO_SCRIPT_OR_TOOL"
        recommended_carrier = "script_or_mcp"
        target_hint = f"for `{parent}`" if parent else "in `tools/` or an existing MCP server"
        next_step = f"Do NOT mint a new skill. Implement a deterministic Python script or MCP tool {target_hint} with unit tests."
    else:
        decision = "REJECT_ANTI_BLOAT"
        recommended_carrier = "none"
        next_step = "Hold proposal until all failed admission gates are satisfied with concrete log/test evidence."

    return {
        "skill_name": name,
        "decision": decision,
        "recommended_carrier": recommended_carrier,
        "passed_count": sum(1 for v in checks.values() if v),
        "total_gates": len(ADMISSION_GATES),
        "checks": checks,
        "failed_gates": failed,
        "next_step": next_step,
        "auto_apply_allowed": False,
    }


def _parse_frontmatter_and_body(text: str) -> tuple[dict[str, str], str]:
    fm: dict[str, str] = {}
    m = re.match(r"\A\ufeff?---\r?\n(.*?)\r?\n---\r?\n?", text, re.DOTALL)
    body = text[m.end() :] if m else text
    if m:
        for ln in m.group(1).splitlines():
            if ":" in ln:
                k, v = ln.split(":", 1)
                fm[k.strip().lower()] = v.strip().strip("'\"")
    return fm, body


def _desc_tokens(text: str) -> set[str]:
    stop = {
        "use", "when", "user", "says", "wants", "the", "and", "for", "with", "from",
        "that", "this", "into", "aris", "skill", "skills", "research", "paper",
        "based", "via", "using", "needs", "need", "about", "across", "more",
    }
    toks = set(re.findall(r"[a-z][a-z0-9_-]{2,}", (text or "").lower()))
    return {t for t in toks if t not in stop}


# Semantic capability families used when description-only Jaccard misses multi-entry fragmentation.
CAPABILITY_FAMILIES: tuple[dict[str, Any], ...] = (
    {
        "family": "literature-and-web-search",
        "anchor": "research-lit",
        "groups": ("lit-search",),
        "members": (
            "research-lit", "arxiv", "alphaxiv", "deepxiv", "semantic-scholar", "openalex",
            "sci-bot", "agent-reach", "exa-search", "webrouter-search", "keenable-search",
            "firecrawl-search", "web-debug-search",
        ),
        "recommendation": "Route source-specific search skills through `research-lit` via `references/sources-*.md` and CLI/MCP tools.",
    },
    {
        "family": "review-and-critique-loops",
        "anchor": "auto-review-loop",
        "keep_distinct": ("research-review",),
        "groups": ("review-loop",),
        "members": ("auto-review-loop", "auto-review-loop-llm", "research-review"),
        "recommendation": "Fold OpenAI-compatible backend (`auto-review-loop-llm`) into `auto-review-loop --reviewer llm-chat` while keeping single-round `research-review` distinct.",
    },
    {
        "family": "proof-and-derivation",
        "anchor": "aris-analysis",
        "keep_distinct": ("proof-writer",),
        "groups": ("theory",),
        "members": ("aris-analysis", "formula-derivation", "proof-writer", "proof-orchestrator", "proof-checker"),
        "recommendation": "Clarify boundaries: keep `aris-analysis`, `proof-writer`, `proof-checker` distinct; consider demoting `formula-derivation` and `proof-orchestrator` to references/modes.",
    },
    {
        "family": "paper-drafting-and-planning",
        "anchor": "paper-writing",
        "groups": ("paper-core",),
        "members": ("paper-writing", "paper-write", "paper-plan"),
        "recommendation": "Consolidate `paper-plan` and `paper-write` as `--phase plan|write` modes inside `paper-writing`.",
    },
    {
        "family": "slides-and-talks",
        "anchor": "paper-talk",
        "groups": ("paper-visuals",),
        "members": ("paper-talk", "paper-slides", "slides-polish"),
        "recommendation": "Consolidate `paper-slides` and `slides-polish` as sub-modes of `paper-talk`.",
    },
    {
        "family": "experiment-execution-and-analysis",
        "anchor": "experiment-bridge",
        "groups": ("experiments",),
        "members": ("experiment-bridge", "run-experiment", "monitor-experiment", "analyze-results"),
        "recommendation": "Fold `run-experiment` and `monitor-experiment` into `experiment-bridge` modes; demote thin `analyze-results` to a reference.",
    },
    {
        "family": "ideation-and-refinement-wrappers",
        "anchor": "research-refine",
        "groups": ("ideation",),
        "members": ("research-refine", "research-refine-pipeline", "research-wiki", "wiki-enrich"),
        "recommendation": "Fold thin wrapper `research-refine-pipeline` into `research-refine` and `wiki-enrich` into `research-wiki`.",
    },
)


def _load_skill_groups(groups_path: Path | None) -> dict[str, dict[str, Any]]:
    """Parse tools/skill-groups.tsv if available."""
    if groups_path is None or not groups_path.is_file():
        return {}
    mapping: dict[str, dict[str, Any]] = {}
    for line in groups_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 5 and parts[0] == "skill":
            reqs = [r.strip() for r in parts[3].split(",") if r.strip() and r.strip() != "-"]
            mapping[parts[1].strip()] = {
                "group": parts[2].strip(),
                "requires": reqs,
                "short_description": parts[4].strip(),
            }
    return mapping


def _parse_events(events_path: Path | None) -> tuple[int, dict[str, int]]:
    if events_path is None or not events_path.is_file():
        return 0, {}
    sessions: set[str] = set()
    invocations: dict[str, int] = {}
    for line in events_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("session"):
            sessions.add(str(ev["session"]))
        # Failed attempts still demonstrate use. Legacy logs only have event.
        if ev.get("tool_kind", ev.get("event")) == "skill_invoke" and ev.get("skill"):
            sname = str(ev["skill"]).strip().lstrip("/")
            invocations[sname] = invocations.get(sname, 0) + 1
        elif ev.get("event") == "slash_command" and ev.get("command"):
            sname = str(ev["command"]).strip().lstrip("/")
            invocations[sname] = invocations.get(sname, 0) + 1
    return len(sessions), invocations


def audit_skill_pruning(
    skills_dirs: list[Path],
    *,
    events_path: Path | None = None,
    groups_path: Path | None = None,
    overlap_threshold: float = 0.42,
    min_sessions_for_unused: int = 5,
    protected_skills: set[str] | frozenset[str] = PROTECTED_SKILLS,
) -> dict[str, Any]:
    """Scan skills, optional group catalog, and optional event log for consolidation candidates (read-only)."""
    if groups_path is None:
        for root in skills_dirs:
            cand = root.resolve().parent / "tools" / "skill-groups.tsv"
            if cand.is_file():
                groups_path = cand
                break
    group_meta = _load_skill_groups(groups_path)

    skill_records: list[dict[str, Any]] = []
    for root in skills_dirs:
        if not root.is_dir():
            continue
        for md in sorted(root.glob("*/SKILL.md")):
            sname = md.parent.name
            if sname == "shared-references" or sname.startswith("skills-codex"):
                continue
            text = md.read_text(encoding="utf-8", errors="replace")
            fm, body = _parse_frontmatter_and_body(text)
            lines = body.splitlines()
            step_headings = len(re.findall(r"(?im)^#{2,3}\s+(?:step|phase|mode|workflow)\b", body))
            code_blocks = len(re.findall(r"```", body)) // 2
            has_refs_dir = (md.parent / "references").is_dir()
            has_scripts_dir = (md.parent / "scripts").is_dir()
            skill_records.append(
                {
                    "name": sname,
                    "path": str(md),
                    "description": fm.get("description", ""),
                    "desc_tokens": _desc_tokens(fm.get("description", "")),
                    "allowed_tools": fm.get("allowed-tools", ""),
                    "body_lines": len(lines),
                    "step_headings": step_headings,
                    "code_blocks": code_blocks,
                    "has_refs_dir": has_refs_dir,
                    "has_scripts_dir": has_scripts_dir,
                    "protected": sname in protected_skills,
                }
            )

    # 1. Merge candidates: high description token Jaccard overlap
    merge_candidates: list[dict[str, Any]] = []
    for i in range(len(skill_records)):
        a = skill_records[i]
        ta = a["desc_tokens"]
        if len(ta) < 4:
            continue
        for j in range(i + 1, len(skill_records)):
            b = skill_records[j]
            tb = b["desc_tokens"]
            if len(tb) < 4:
                continue
            union = ta | tb
            inter = ta & tb
            jacc = len(inter) / len(union) if union else 0.0
            if jacc >= overlap_threshold:
                merge_candidates.append(
                    {
                        "skills": [a["name"], b["name"]],
                        "jaccard_overlap": round(jacc, 3),
                        "shared_tokens": sorted(inter)[:12],
                        "recommendation": "Inspect trigger confusion; either merge into one workflow with references or disambiguate descriptions.",
                    }
                )
    merge_candidates.sort(key=lambda x: -x["jaccard_overlap"])

    # 2. Demote-to-reference candidates: short declarative skills with no workflow steps/scripts/tools
    demote_candidates: list[dict[str, Any]] = []
    for s in skill_records:
        if s["protected"]:
            continue
        uses_exec_tools = any(tok in s["allowed_tools"] for tok in ("Bash", "mcp__", "Write", "Edit", "Agent"))
        if s["step_headings"] == 0 and s["code_blocks"] == 0 and not s["has_scripts_dir"] and not uses_exec_tools:
            demote_candidates.append(
                {
                    "skill": s["name"],
                    "path": s["path"],
                    "body_lines": s["body_lines"],
                    "reason": "No multi-step workflow headings, no executable scripts/tools; appears to be static domain guidance suitable for a references/*.md file.",
                }
            )

    # 3. Retire/archive candidates: zero invocations across sufficient logged sessions
    session_count, invocations = _parse_events(events_path)
    retire_candidates: list[dict[str, Any]] = []
    unused_check_status = "insufficient_sessions"
    if session_count >= min_sessions_for_unused:
        unused_check_status = "evaluated"
        for s in skill_records:
            if s["protected"]:
                continue
            cnt = invocations.get(s["name"], 0)
            if cnt == 0:
                retire_candidates.append(
                    {
                        "skill": s["name"],
                        "path": s["path"],
                        "invocations": 0,
                        "sessions_observed": session_count,
                        "recommendation": "Zero invocations over observed window; verify via trigger_eval.py whether omitted or genuinely redundant before staging archival.",
                    }
                )

    # 4. Semantic capability-family fragmentation audit (works even without events.jsonl)
    by_name = {s["name"]: s for s in skill_records}
    family_overlap_candidates: list[dict[str, Any]] = []
    for fam in CAPABILITY_FAMILIES:
        present = [name for name in fam["members"] if name in by_name]
        # Also include any additional skill assigned to the same catalog group(s)
        if group_meta and fam["family"] == "literature-and-web-search":
            for sname, meta in sorted(group_meta.items()):
                if meta["group"] in fam["groups"] and sname in by_name and sname not in present:
                    present.append(sname)
        keep_distinct = set(fam.get("keep_distinct", ()))
        non_protected = [name for name in present if not by_name[name]["protected"]]
        if len(present) >= 2 and len(non_protected) >= 1:
            anchor = fam["anchor"] if fam["anchor"] in by_name else present[0]
            fold_targets = [
                name for name in present
                if name != anchor and name not in keep_distinct and not by_name[name]["protected"]
            ]
            if fold_targets:
                family_overlap_candidates.append(
                    {
                        "family": fam["family"],
                        "anchor": anchor,
                        "present_skills": present,
                        "keep_distinct": sorted(k for k in keep_distinct if k in by_name),
                        "candidate_fold_or_demote": fold_targets,
                        "protected_members": [name for name in present if by_name[name]["protected"]],
                        "skill_count": len(present),
                        "recommendation": fam["recommendation"],
                    }
                )
    family_overlap_candidates.sort(key=lambda x: (-len(x["candidate_fold_or_demote"]), x["family"]))

    # 5. Thin/wrapper skill audit (short skills or pure 2-skill wrappers with no scripts/refs)
    thin_wrapper_candidates: list[dict[str, Any]] = []
    for s in skill_records:
        if s["protected"]:
            continue
        meta = group_meta.get(s["name"], {})
        reqs = meta.get("requires", [])
        if (s["body_lines"] <= 100 and not s["has_scripts_dir"] and not s["has_refs_dir"]) or (
            s["name"].endswith("-pipeline") and len(reqs) == 2 and s["body_lines"] <= 220
        ):
            thin_wrapper_candidates.append(
                {
                    "skill": s["name"],
                    "body_lines": s["body_lines"],
                    "group": meta.get("group"),
                    "requires": reqs,
                    "recommendation": "Review for merging into its parent workflow or demoting to a references/*.md note.",
                }
            )

    potential_reduction = len({
        sname
        for item in family_overlap_candidates
        for sname in item["candidate_fold_or_demote"]
    })

    return {
        "skills_scanned": len(skill_records),
        "protected_skills_count": sum(1 for s in skill_records if s["protected"]),
        "sessions_observed": session_count,
        "unused_check_status": unused_check_status,
        "invocation_counts": dict(sorted(invocations.items(), key=lambda kv: (-kv[1], kv[0]))) if invocations else {},
        "merge_candidates": merge_candidates,
        "demote_to_reference_candidates": demote_candidates,
        "retire_candidates": retire_candidates,
        "family_overlap_candidates": family_overlap_candidates,
        "thin_wrapper_candidates": thin_wrapper_candidates,
        "consolidation_summary": {
            "current_skills": len(skill_records),
            "family_consolidation_candidates": potential_reduction,
            "projected_skills_after_family_consolidation": len(skill_records) - potential_reduction,
        },
        "auto_apply_allowed": False,
        "note": "Read-only advisory output. Any skill merge, demotion, or retirement must pass cross-model review and human `/meta-apply`.",
    }


def _load_json_arg(raw: str) -> dict[str, Any]:
    if raw.startswith("@"):
        data = json.loads(Path(raw[1:]).read_text(encoding="utf-8"))
    elif Path(raw).is_file():
        data = json.loads(Path(raw).read_text(encoding="utf-8"))
    else:
        data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Proposal JSON must be an object")
    return data


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="skill_hygiene",
        description="ARIS Skill Anti-Bloat Admission Gate & Periodic Pruning Audit (read-only)",
    )
    sub = p.add_subparsers(dest="command", required=True)

    p_adm = sub.add_parser("admit", help="Evaluate a proposed new Skill against the 6 anti-bloat gates")
    p_adm.add_argument("--proposal", required=True, help="JSON string or path to proposal JSON")

    p_pr = sub.add_parser("prune", help="Audit skill directories for merge, demote-to-reference, and retire candidates")
    p_pr.add_argument("--skills-dir", action="append", default=[], help="Skill directory to scan (repeatable; defaults to skills/)")
    p_pr.add_argument("--events", default=None, help="Optional path to .aris/meta/events.jsonl")
    p_pr.add_argument("--groups", default=None, help="Optional path to tools/skill-groups.tsv")
    p_pr.add_argument("--overlap-threshold", type=float, default=0.42, help="Description Jaccard threshold (default: 0.42)")
    p_pr.add_argument("--min-sessions", type=int, default=5, help="Min sessions before flagging zero-invocation skills")

    args = p.parse_args(argv)
    if args.command == "admit":
        result = evaluate_new_skill_proposal(_load_json_arg(args.proposal))
    else:
        dirs = [Path(d) for d in (args.skills_dir or ["skills"])]
        ev = Path(args.events) if args.events else None
        grp = Path(args.groups) if args.groups else None
        result = audit_skill_pruning(
            dirs,
            events_path=ev,
            groups_path=grp,
            overlap_threshold=args.overlap_threshold,
            min_sessions_for_unused=args.min_sessions,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
