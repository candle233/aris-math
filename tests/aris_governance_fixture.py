"""Translate synthetic review flags into a disposable reviewer response for tests only."""
from tools.meta_opt import loop_governance


def exercise(root, run_id, stage, data, snapshot=None):
    def reply(request_id, base, target):
        return loop_governance.SimulationReview(
            request_id=request_id if data.get("fresh") is True else "earlier",
            selected_sha256=target if data.get("human_selected") is True else "",
            target_sha256=target if data.get("target_matches") is True else "",
            base_sha256=base,
            author="gpt",
            reviewer=("claude" if data.get("independent") is True else
                      "codex" if data.get("independent") is False else "unknown"),
            source=data.get("source", "simulation"), verdict=data.get("jury"),
        )

    return loop_governance.exercise(root, run_id, stage, data, snapshot, reviewer=reply)
