"""Compile the bundled theorem in a pinned Mathlib checkout and inspect its axioms."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess

MATHLIB = "c44e0c8ee63ca166450922a373c7409c5d26b00b"
TOOLCHAIN = "leanprover/lean4:v4.19.0"
THEOREM = Path(__file__).resolve().parents[1] / "skills/aris-analysis/references/CompactUniform.lean"
ALLOWED = {"propext", "Classical.choice", "Quot.sound"}


def check_axioms(output):
    matches = re.findall(r"'ArisAnalysis\.compactUniform' depends on axioms:\s*\[([^\]]*)\]", output)
    if len(matches) != 1 or {item.strip() for item in matches[0].split(",")} != ALLOWED:
        raise ValueError("Missing or unexpected axiom report for ArisAnalysis.compactUniform")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mathlib", type=Path)
    parser.add_argument("--fetch-cache", action="store_true")
    args = parser.parse_args()
    root = args.mathlib.resolve()

    def output(*cmd):
        return subprocess.check_output(cmd, cwd=root, encoding="utf-8").strip()

    if output("git", "rev-parse", "HEAD") != MATHLIB or (
        root / "lean-toolchain"
    ).read_text(encoding="utf-8").strip() != TOOLCHAIN:
        parser.error("Use a Mathlib v4.19.0 checkout with Lean 4.19.0")
    if not output("lean", "--version").startswith("Lean (version 4.19.0,"):
        parser.error("Unexpected active Lean version")
    if args.fetch_cache:
        imports = re.findall(r"^import (Mathlib\.[\w.]+)$", THEOREM.read_text(encoding="utf-8"), re.M)
        files = [module.replace(".", "/") + ".lean" for module in imports]
        subprocess.run(["lake", "exe", "cache", "get", *files], cwd=root, check=True)
    result = subprocess.run(["lake", "env", "lean", str(THEOREM)], cwd=root,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
    print(result.stdout)
    result.check_returncode()
    check_axioms(result.stdout)


if __name__ == "__main__":
    main()
