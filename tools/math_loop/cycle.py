"""Journal transitions for opt-in research, critique, repair and follow-up questions.

Internal critiques never mint a proof-verification receipt. Only the existing
proof-checker / Wiki path can supply reusable evidence.
"""

from __future__ import annotations

from .journal import digest, require

CHECKS = ("domain", "quantifiers", "assumptions", "argument", "limits")
CANDIDATES = ("proof_candidate", "counterexample_candidate")
PHASE_ACTIONS = {
    "review": "audit the exact candidate, including definitions, quantifiers, hypotheses and limits",
    "repair": "address every outstanding issue and give the complete revised argument",
    "propose": "propose distinct testable follow-ups and estimate their value and feasibility",
}


def enable(s, entry):
    auto = s["automation"] = {
        "phase": "research",
        "max_repairs": entry["max_repairs"],
        "directions": entry["directions"],
        "provider_digest": entry.get("provider_digest"),
        "local_literature": entry.get("local_literature", False),
        "extensions": 0,
        "repairs": 0,
        "candidate_step": None,
        "critique_step": None,
        "completed": [],
        "reviews": 0,
    }
    if s["waiting"]:
        candidate = next(
            i
            for i in range(len(s["events"]) - 1, -1, -1)
            if s["events"][i]["target"] == s["head"] and s["events"][i]["type"] == "proof_candidate"
        )
        auto.update(phase="review", candidate_step=candidate + 1)
        s["waiting"] = False


def special_reply(s, task, reply, canonical):
    """Validate exact phase and scope before any append. Return new goal rows if needed."""
    auto = s.get("automation")
    kind = reply["type"]
    if not auto:
        require(kind not in ("review", "directions"), "autonomous phase required")
        return []
    if kind in ("tool_failure", "input_invalid"):
        return []
    phase = auto["phase"]
    require(
        not set(reply).intersection({"domain", "quantifiers", "revision_scope"})
        or reply.get("revision_statement"),
        "cannot alter the frozen domain or quantifiers",
    )
    require(
        (kind == "review") == (phase == "review") and (kind == "directions") == (phase == "propose"),
        "response for wrong research phase",
    )
    require(
        not reply.get("revision_statement") or task["target"] != s["head"],
        "resolve the original claim first; put stronger assumptions in a separate direction",
    )
    if phase == "repair" and kind != "no_progress":
        require(kind in CANDIDATES, "a repair must supply a complete replacement candidate")
        old = s["history"][auto["candidate_step"] - 1]
        require(canonical(old["detail"]) != canonical(reply["detail"]), "unchanged repair")
    if kind == "review":
        checks = reply.get("checks")
        issues = reply.get("issues")
        require(
            isinstance(checks, dict)
            and set(checks) == set(CHECKS)
            and all(
                value in ("ok", "gap") or (key == "limits" and value == "na") for key, value in checks.items()
            ),
            "incomplete semantic checks",
        )
        require(
            isinstance(issues, list) and all(isinstance(x, str) and x.strip() for x in issues),
            "review issues must be strings",
        )
        if reply.get("verdict") == "PASS":
            require(not issues and "gap" not in checks.values(), "PASS contradicts review")
        else:
            require(
                reply.get("verdict") == "REVISE" and issues and "gap" in checks.values(),
                "revision needs an actionable gap",
            )
    if kind != "directions":
        return []
    options = reply.get("options")
    require(isinstance(options, list) and 1 <= len(options) <= 6, "expected 1-6 directions")
    used = {canonical(r["statement"]).casefold() for r in s["rows"].values() if r["kind"] == "goal"}
    ranked = []
    for item in options:
        require(
            isinstance(item, dict)
            and all(isinstance(item.get(k), str) and item[k].strip() for k in ("statement", "rationale"))
            and all(type(item.get(k)) is int and 1 <= item[k] <= 5 for k in ("value", "feasibility")),
            "invalid direction or score",
        )
        key = canonical(item["statement"]).casefold()
        if key not in used:
            ranked.append(item)
            used.add(key)
    require(ranked, "directions repeat existing goals")
    best = max(ranked, key=lambda r: (r["value"] * r["feasibility"], r["value"]))
    new = "followup-" + digest([s["head"], best])[:20] + "@1"
    require(new not in s["rows"], "direction already exists")
    return [
        dict(
            id=new,
            ctx=s["ctx"],
            kind="goal",
            name="follow-up",
            statement=best["statement"],
            scope="exact context",
            derived_from=[s["head"]],
            rationale=best["rationale"],
            value=best["value"],
            feasibility=best["feasibility"],
        )
    ]


def advance(s, event, reply):
    auto = s["automation"]
    kind = reply["type"]
    step = len(s["events"])
    if kind == "no_progress" and auto["phase"] == "repair":
        if auto["repairs"] >= auto["max_repairs"]:
            auto["phase"] = "blocked"
        else:
            auto["repairs"] += 1
    elif kind in CANDIDATES and "revision" not in event:
        s["waiting"] = False
        auto.update(phase="review", candidate_step=step)
    elif kind == "review":
        auto["reviews"] += 1
        event["candidate_step"] = auto["candidate_step"]
        auto["critique_step"] = step
        if reply["verdict"] == "REVISE":
            if auto["repairs"] >= auto["max_repairs"]:
                auto["phase"] = "blocked"
            else:
                auto.update(phase="repair", repairs=auto["repairs"] + 1)
            return
        auto["completed"].append(
            dict(
                target=event["target"],
                candidate_step=auto["candidate_step"],
                review_step=step,
                repairs=auto["repairs"],
                status="pending_formal_review",
            )
        )
        auto.update(repairs=0, phase="research")
        if event["target"] != s["head"]:
            if s["history"][auto["candidate_step"] - 1]["type"] == "counterexample_candidate":
                if event["route"]:
                    s["blocked"].add(event["route"])
        elif auto["extensions"] < auto["directions"]:
            auto["phase"] = "propose"
        else:
            auto["phase"] = "finished"
            s["waiting"] = True
    elif kind == "directions":
        auto.update(
            phase="research", extensions=auto["extensions"] + 1, candidate_step=None, critique_step=None
        )
        event["direction"] = event.pop("revision")


def action(s, advice):
    auto = s.get("automation")
    if not auto or auto["phase"] not in PHASE_ACTIONS:
        return advice
    phase = auto["phase"]
    candidate = s["events"][auto["candidate_step"] - 1]
    rid = candidate["route"]
    path = candidate.get("route_path", [rid] if rid else [])
    return dict(
        target=candidate["target"],
        route=rid,
        route_path=path,
        method=phase,
        reason=PHASE_ACTIONS[phase],
        ranking=[],
        excluded=[],
        unresolved=[],
    )


def _literature_hints(root, goal, ctx, order):
    """Read only a local sparse index. These are suggestions, never registered proof inputs."""
    from tools.math_rag import KnowledgeStore

    hints = []
    with KnowledgeStore(root / ".aris/knowledge/math_kb.sqlite", read_only=True, embed_url="") as db:
        for hit in db.search(goal["statement"][:1500], limit=3)["hits"]:
            check = db.check_assumptions(
                hit["reference"],
                ctx.get("model_context", {}),
                target_quantifiers=order,
                target_statement=goal["statement"],
            )
            hints.append(
                dict(
                    reference=hit["reference"],
                    excerpt=hit["excerpt"][:800],
                    quantifier_mismatch=check["quantifier_mismatch"],
                    screen=check["verdict"],
                    missing=check["missing_obligations"],
                    proof_verdict=None,
                )
            )
    return hints


def enrich(s, task, root):
    """Attach full proof and feedback, including long text omitted by normal summary packets."""
    auto = s.get("automation")
    if not auto:
        return
    from tools.math_rag.schema import extract_quantifiers

    goal = s["rows"][task["target"]]
    order = goal.get("quantifiers")
    if (
        not isinstance(order, list)
        or not order
        or any(q not in ("forall", "exists", "exists_unique") for q in order)
    ):
        order = extract_quantifiers(goal["statement"])
    task["quantifier_order"] = order
    if auto["local_literature"]:
        task["literature_hints"] = _literature_hints(root, goal, s["rows"][s["ctx"]], order)
    task["research_question"] = s["rows"][s["spec"]["goal"]]["statement"]
    phase = auto["phase"]
    if phase in PHASE_ACTIONS:
        forms = {
            "review": (["review"], ["detail", "checks", "issues", "verdict"]),
            "repair": ([*CANDIDATES, "no_progress"], ["detail"]),
            "propose": (["directions"], ["detail", "options"]),
        }
        task["expected"]["type"], task["expected"]["required"] = forms[phase]
        task["candidate"] = s["history"][auto["candidate_step"] - 1]
        if phase == "repair":
            task["critique"] = s["history"][auto["critique_step"] - 1]
        if phase == "propose":
            task["previous_questions"] = [r["statement"] for r in s["rows"].values() if r["kind"] == "goal"]
    if phase == "review":
        # Do not anchor the new critic on an earlier rejection. Provide the
        # actual numerical/symbolic receipt if the candidate relies on it.
        for event in reversed(s["events"]):
            if event["target"] == task["target"] and event.get("artifact", {}).get("report"):
                task["latest_check"] = event["artifact"]["report"]
                break
    if phase == "research" and task["goal"].get("derived_from"):
        for result in reversed(auto["completed"]):
            if result["target"] in task["goal"]["derived_from"]:
                task["parent_result"] = {
                    "statement": s["rows"][result["target"]]["statement"],
                    "candidate": s["history"][result["candidate_step"] - 1],
                    "status": result["status"],
                }
                break
    if task["route"] and (task["method"] == "check_rule" or phase in ("review", "repair")):
        task["premise_proofs"] = [
            s["history"][result["candidate_step"] - 1]
            for result in auto["completed"]
            if result["target"] in s["rows"][task["route"]]["needs"]
        ]


def report(s, view):
    lines = [
        "# " + view["run_id"],
        "",
        "Internal research record · " + view["status"],
        "",
        "All automatic reviews are advisory. Formal review is separate.",
        "",
    ]
    for i, (event, reply) in enumerate(zip(s["events"], s["history"]), 1):
        target = event["target"]
        lines.extend(
            [
                f"## {i}. {target} · {event['method']} · {event['type']}",
                "",
                s["rows"][target]["statement"],
                "",
                event["detail"],
                "",
            ]
        )
        if event["type"] == "review" and "candidate_step" in event:
            lines.extend(
                [
                    f"Candidate #{event['candidate_step']} · {reply['verdict']}",
                    "",
                    " · ".join(f"{k}={v}" for k, v in reply["checks"].items()),
                    "",
                    *["- " + item for item in reply["issues"]],
                    "",
                ]
            )
        if event.get("direction"):
            for item in reply["options"]:
                lines.extend(
                    [
                        f"- {item['statement']} ({item['value']} × {item['feasibility']})",
                        "  " + item["rationale"],
                    ]
                )
            lines.extend(["Next · " + s["rows"][event["direction"]]["statement"], ""])
    return "\n".join(lines)
