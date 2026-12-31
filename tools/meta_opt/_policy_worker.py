"""Public replay worker. Evaluate a fixed vocabulary, never executable proposals."""
import json
import sys


def check(name, record):
    if name == "context":
        return record["source_context"] == record["context"]
    if name == "binding":
        return record["statement_sha256"] == record["reviewed_sha256"]
    if name == "current":
        return record["dependency"] == "current"
    if name == "time":
        return record["published_at"] <= record["decision_at"]
    if name == "window":
        samples = record["sample_times"]
        return bool(samples) and all(t <= record["decision_at"] for t in samples)
    if name == "coverage":
        return set(record["required"]) <= set(record["covered"])
    if name == "independent":
        return (record["review"] == "complete"
                and record["author_family"] != record["review_family"])
    if name == "refutation":
        return record["target"] not in record["refuted"]
    if name == "challenge":
        return record["target"] not in record["open_challenges"]
    if name == "route":
        return record["route"] not in record["failed_routes"]
    if name == "scope":
        return set(record["assumptions"]) <= set(record["available"])
    if name == "memory":
        return record["memory_version"] == record["target"]
    raise ValueError("unknown check")


def evaluate(record, checks, limit):
    trace = []
    for name in checks:
        if len(trace) >= limit:
            return {"screen": "unresolved", "reason": "check_budget", "trace": trace}
        trace.append(name)
        if not check(name, record):
            return {"screen": "block", "reason": name, "trace": trace}
    return {"screen": "allow", "reason": "checks_passed", "trace": trace}


if __name__ == "__main__":
    request = json.load(sys.stdin)
    print(json.dumps(evaluate(request["record"], request["checks"], request["limit"])))
