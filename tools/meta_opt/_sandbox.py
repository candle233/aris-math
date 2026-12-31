"""Private project-local artifacts for public regression studies."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from tools.claim_ledger import atomic, digest
from tools.meta_opt.paired_replay import require


def project(root: Path) -> Path:
    folder = Path(root).resolve(strict=True)
    for part in (".aris", "meta", "rsi"):
        child = folder / part
        require(not child.is_symlink() and child.resolve() == child, "unsafe sandbox redirect")
        child.mkdir(mode=0o700, exist_ok=True)
        folder = child
    return folder


def workspace(root: Path) -> Path:
    # No filenames or destinations supplied by the policy, dataset or run ID.
    return Path(tempfile.mkdtemp(prefix="trial-", dir=project(root)))


def save(path: Path, data: object) -> None:
    atomic(path, json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n")


def quarantine(root: Path, family: str) -> Path:
    require(isinstance(family, str) and family.strip(), "missing family")
    return project(root) / ("exposed-" + digest(family.encode()) + ".json")


def quarantined(root: Path, family: str) -> bool:
    return any(quarantine(root, key).exists() for key in ("*", family))


def disposition(*, critical, comparable, covered, exposed, improved):
    """No score authorizes a production change, including a net improvement."""
    if critical:
        return "REJECT"
    if exposed or not comparable or not covered:
        return "REFUSE"
    return "PROPOSAL_ONLY" if improved else "NO_GAIN"
