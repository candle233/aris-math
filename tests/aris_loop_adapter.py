"""Translate the external JSON protocol to the shipping driver. Test backends only."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.math_loop.session import Replay, Session  # noqa: E402
from tools.math_loop.journal import decode  # noqa: E402


def request(root, data):
    op = data.pop("op")
    run_id = data.pop("run_id")
    if op == "govern":
        from aris_governance_fixture import exercise
        if data.pop("synthetic") is not True:
            raise ValueError("sandbox fixtures only")
        return exercise(root, run_id, data["stage"], data["input"], data.get("snapshot"))
    session = Session(root, run_id)
    if op in ("run", "step"):
        return session.run(Replay(data["replies"] if op == "run" else [data]))
    if op not in ("start", "status", "resume", "changed", "cancel"):
        raise ValueError("unsupported operation")
    return getattr(session, op)(**data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    result = request(parser.parse_args().root, decode(sys.stdin.buffer.read()))
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
