#!/usr/bin/env python3
"""Locate this installed skill's ARIS checkout, including copy installs."""
import os
from pathlib import Path
import sys


def candidate_roots():
    here = Path(__file__).resolve()
    # Prefer the repository or plugin that actually owns this launcher.
    yield from (parent for parent in here.parents if (parent / ".codex-plugin/plugin.json").is_file())
    if os.getenv("ARIS_REPO"):
        yield Path(os.environ["ARIS_REPO"])
    for folder in (Path.cwd(), *Path.cwd().parents):
        for name in ("installed-skills-codex.txt", "installed-skills.txt"):
            manifest = folder / ".aris" / name
            if not manifest.is_file():
                continue
            for line in manifest.read_text(encoding="utf-8-sig").splitlines():
                key, _, value = line.partition("\t")
                if key == "repo_root" and value:
                    # Git Bash writes /c/... on Windows. Native Python needs C:/...
                    if os.name == "nt" and len(value) >= 3 and value[0] == "/" and value[2] == "/":
                        value = value[1] + ":" + value[2:]
                    yield Path(value)
    pointer = Path.home() / ".aris/repo"
    if pointer.is_file():
        yield Path(pointer.read_text(encoding="utf-8-sig").strip())


if __name__ == "__main__":
    for root in candidate_roots():
        driver = root / "tools/aris_math.py"
        if driver.is_file() and (root / "tools/math_loop/session.py").is_file():
            sys.dont_write_bytecode = True
            sys.path.insert(0, str(root.resolve()))
            from tools.math_loop.cli import main
            raise SystemExit(main())
    raise SystemExit("Unable to locate ARIS Math. Set ARIS_REPO to the trusted ARIS checkout.")
