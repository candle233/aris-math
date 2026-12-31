#!/usr/bin/env python3
"""Codex mirror drift auditor and safe sync helper (`skills/` -> `skills/skills-codex/`).

Addresses dual-maintenance drift between mainline `skills/` and `skills/skills-codex/`:
  - `check`:         audit parity, forbidden Codex strings, supporting `scripts/`/`references/`
                     asset drift, and H2 section-structure parity (read-only).
  - `sync-assets`:   dry-run (or `--apply`) copy of pure supporting `scripts/` and `references/`
                     assets that contain no forbidden mainline reviewer tokens.
  - `scaffold`:      generate a mechanically adapted Codex `SKILL.md` draft from mainline
                     `skills/<name>/SKILL.md` (flagging any remaining reviewer blocks for review).
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
MAIN_SKILLS = REPO_ROOT / "skills"
CODEX_SKILLS = MAIN_SKILLS / "skills-codex"

FORBIDDEN_CODEX_TOKENS = (
    "mcp__codex__codex",
    "codex-reply",
    "reviewer-continuation",
    "threadId",
)

MAINLINE_PATH_LEAKS = (
    ".aris/tools",
    ".aris/installed-skills.txt",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _skill_names(root: Path) -> set[str]:
    return {p.parent.name for p in root.glob("*/SKILL.md")}


def _h2_headings(text: str) -> list[str]:
    return [m.group(1).strip() for m in re.finditer(r"(?m)^##\s+(.+)$", text)]


def _iter_support_files(skill_dir: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    for sub in ("scripts", "references"):
        base = skill_dir / sub
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                files[p.relative_to(skill_dir).as_posix()] = p
    return files


def audit_codex_sync(main_root: Path = MAIN_SKILLS, codex_root: Path = CODEX_SKILLS) -> dict[str, Any]:
    main_names = _skill_names(main_root)
    codex_names = _skill_names(codex_root)
    missing_in_codex = sorted(main_names - codex_names)
    extra_in_codex = sorted(codex_names - main_names)

    main_shared = {p.name for p in (main_root / "shared-references").glob("*.md")}
    codex_shared = {p.name for p in (codex_root / "shared-references").glob("*.md")}

    forbidden_hits: list[dict[str, Any]] = []
    asset_drift: list[dict[str, Any]] = []
    heading_drift: list[dict[str, Any]] = []

    for name in sorted(main_names & codex_names):
        main_md = (main_root / name / "SKILL.md").read_text(encoding="utf-8", errors="replace")
        codex_md = (codex_root / name / "SKILL.md").read_text(encoding="utf-8", errors="replace")

        bad = [tok for tok in FORBIDDEN_CODEX_TOKENS if tok in codex_md]
        if bad:
            forbidden_hits.append({"skill": name, "tokens": bad})

        mh2, ch2 = _h2_headings(main_md), _h2_headings(codex_md)
        if len(mh2) != len(ch2):
            heading_drift.append({"skill": name, "main_h2_count": len(mh2), "codex_h2_count": len(ch2)})

        main_assets = _iter_support_files(main_root / name)
        codex_assets = _iter_support_files(codex_root / name)
        for rel in sorted(set(main_assets) | set(codex_assets)):
            mp, cp = main_assets.get(rel), codex_assets.get(rel)
            if mp and not cp:
                asset_drift.append({"skill": name, "asset": rel, "status": "missing_in_codex"})
            elif cp and not mp:
                asset_drift.append({"skill": name, "asset": rel, "status": "codex_only"})
            elif mp and cp and _sha256(mp) != _sha256(cp):
                asset_drift.append({"skill": name, "asset": rel, "status": "content_differs"})

    ok = not (missing_in_codex or extra_in_codex or forbidden_hits or (main_shared ^ codex_shared))
    return {
        "ok": ok,
        "main_skills_count": len(main_names),
        "codex_skills_count": len(codex_names),
        "missing_in_codex": missing_in_codex,
        "extra_in_codex": extra_in_codex,
        "missing_shared_references": sorted(main_shared - codex_shared),
        "extra_shared_references": sorted(codex_shared - main_shared),
        "forbidden_token_violations": forbidden_hits,
        "support_asset_drift_count": len(asset_drift),
        "support_asset_drift": asset_drift,
        "heading_count_drift_count": len(heading_drift),
        "heading_count_drift": heading_drift,
    }


def sync_support_assets(
    main_root: Path = MAIN_SKILLS,
    codex_root: Path = CODEX_SKILLS,
    *,
    apply: bool = False,
) -> dict[str, Any]:
    """Copy clean `scripts/` and `references/` assets from mainline into Codex mirror."""
    actions: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    for name in sorted(_skill_names(main_root) & _skill_names(codex_root)):
        main_assets = _iter_support_files(main_root / name)
        codex_assets = _iter_support_files(codex_root / name)
        for rel, src in main_assets.items():
            dst = codex_root / name / rel
            if rel in codex_assets and _sha256(src) == _sha256(dst):
                continue
            raw = src.read_text(encoding="utf-8", errors="replace")
            if any(tok in raw for tok in (*FORBIDDEN_CODEX_TOKENS, *MAINLINE_PATH_LEAKS)):
                skipped.append({"skill": name, "asset": rel, "reason": "contains mainline-specific tokens"})
                continue
            actions.append({"skill": name, "asset": rel, "action": "copy" if not dst.exists() else "update"})
            if apply:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
    return {"applied": apply, "actions": actions, "skipped": skipped}


def scaffold_codex_skill(
    skill_name: str,
    main_root: Path = MAIN_SKILLS,
    codex_root: Path = CODEX_SKILLS,
    *,
    apply: bool = False,
) -> dict[str, Any]:
    """Mechanically adapt a mainline SKILL.md into a Codex mirror draft."""
    src = main_root / skill_name / "SKILL.md"
    if not src.is_file():
        raise FileNotFoundError(f"Mainline skill not found: {src}")
    text = src.read_text(encoding="utf-8").lstrip("\ufeff")
    adapted = text.replace(".aris/installed-skills.txt", ".aris/installed-skills-codex.txt")
    adapted = adapted.replace(".aris/tools/", "${ARIS_REPO}/tools/")
    remaining_manual = [tok for tok in FORBIDDEN_CODEX_TOKENS if tok in adapted]
    dst = codex_root / skill_name / "SKILL.md"
    if apply and not remaining_manual:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(adapted, encoding="utf-8", newline="\n")
    return {
        "skill": skill_name,
        "source": str(src),
        "target": str(dst),
        "applied": bool(apply and not remaining_manual),
        "manual_review_required": bool(remaining_manual),
        "remaining_forbidden_tokens": remaining_manual,
        "preview_lines": len(adapted.splitlines()),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="Audit parity and drift between skills/ and skills/skills-codex/")

    p_sync = sub.add_parser("sync-assets", help="Sync clean scripts/ and references/ assets into Codex mirror")
    p_sync.add_argument("--apply", action="store_true", help="Write changes (default: dry-run)")

    p_scaf = sub.add_parser("scaffold", help="Mechanically adapt a mainline SKILL.md for skills-codex/")
    p_scaf.add_argument("skill", help="Skill directory name")
    p_scaf.add_argument("--apply", action="store_true", help="Write target SKILL.md if zero forbidden tokens remain")

    args = parser.parse_args(argv)
    if args.command == "check":
        report = audit_codex_sync()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    if args.command == "sync-assets":
        report = sync_support_assets(apply=args.apply)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    report = scaffold_codex_skill(args.skill, apply=args.apply)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not report["manual_review_required"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
