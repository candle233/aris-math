#!/usr/bin/env python3
"""Integration tests for the natively bundled Lean 4 skill, subagents, and runtime."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LEAN4_TOOLS = REPO_ROOT / "tools" / "lean4"
LEAN4_SKILL = REPO_ROOT / "skills" / "lean4"
LEAN4_CODEX = REPO_ROOT / "skills" / "skills-codex" / "lean4"
AGENTS_DIR = REPO_ROOT / "agents"
BUNDLED_AGENTS = (
    "axiom-eliminator.md",
    "proof-golfer.md",
    "proof-repair.md",
    "sorry-filler-deep.md",
)


def _find_bash() -> str | None:
    for candidate in (
        shutil.which("bash"),
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


class Lean4IntegrationTests(unittest.TestCase):
    def test_mainline_and_codex_skill_trees_exist(self):
        for root in (LEAN4_SKILL, LEAN4_CODEX):
            self.assertTrue((root / "SKILL.md").is_file(), root)
            self.assertGreaterEqual(len(list((root / "commands").glob("*.md"))), 12)
            self.assertGreaterEqual(len(list((root / "references").glob("*.md"))), 30)

    def test_bundled_agents_and_relative_links_resolve(self):
        link_re = re.compile(r"\]\((\.\./skills/lean4/references/[^)#]+)")
        for name in BUNDLED_AGENTS:
            agent_file = AGENTS_DIR / name
            self.assertTrue(agent_file.is_file(), f"missing bundled agent: {name}")
            text = agent_file.read_text(encoding="utf-8")
            links = link_re.findall(text)
            self.assertTrue(links, f"{name} should reference skills/lean4/references/")
            for rel in links:
                target = (AGENTS_DIR / rel).resolve()
                self.assertTrue(target.is_file(), f"{name} broken link: {rel}")

    def test_no_machine_specific_hardcoded_paths_or_pycache(self):
        forbidden = ("Mechrevo", ".gemini/config/plugins/lean4", ".gemini\\config\\plugins\\lean4")
        roots = (LEAN4_TOOLS, LEAN4_SKILL, LEAN4_CODEX)
        for root in roots:
            for p in root.rglob("*"):
                self.assertNotIn("__pycache__", p.parts, f"pycache leaked: {p}")
                self.assertNotEqual(p.suffix, ".pyc", f"pyc leaked: {p}")
                if not p.is_file():
                    continue
                txt = p.read_text(encoding="utf-8", errors="ignore")
                for needle in forbidden:
                    self.assertNotIn(needle, txt, f"{p.relative_to(REPO_ROOT)} contains hardcoded {needle!r}")
        for name in BUNDLED_AGENTS:
            txt = (AGENTS_DIR / name).read_text(encoding="utf-8")
            for needle in forbidden:
                self.assertNotIn(needle, txt, f"agents/{name} contains hardcoded {needle!r}")

    def test_bundled_runtime_wrappers_have_lf_and_cli_works(self):
        wrappers = sorted((LEAN4_TOOLS / "bin").glob("lean4-skills-*"))
        self.assertGreaterEqual(len(wrappers), 21)
        for w in wrappers:
            self.assertNotIn(b"\r\n", w.read_bytes(), f"CRLF in wrapper {w.name}")

        # Smoke test host-agnostic command argument parser
        parser_script = LEAN4_TOOLS / "lib" / "scripts" / "parse_command_args.py"
        p = subprocess.run(
            # Keep the smoke test from writing caches into the runtime it audits.
            [sys.executable, "-B", str(parser_script), "prove", "--", "--commit=ask Foo.lean"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(p.returncode, 0, p.stderr)
        parsed = json.loads(p.stdout)
        self.assertEqual(parsed.get("command"), "prove")
        self.assertEqual(parsed.get("errors"), [])
        self.assertEqual(parsed["positionals"]["scope"], "Foo.lean")
        self.assertEqual(parsed["options"]["--commit"]["value"], "ask")

        # Smoke test bundled preflight --aris when bash is available
        bash = _find_bash()
        if bash:
            pf = subprocess.run(
                [bash, str(LEAN4_TOOLS / "bin" / "lean4-skills-preflight"), "--aris"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(pf.returncode, 0, pf.stderr)
            self.assertIn("ARIS bundled Lean4 runtime ready", pf.stdout)

    def test_lean_formalize_synergy_and_optional_lsp_setup(self):
        for path in (
            REPO_ROOT / "skills" / "lean-formalize" / "SKILL.md",
            REPO_ROOT / "skills" / "skills-codex" / "lean-formalize" / "SKILL.md",
        ):
            txt = path.read_text(encoding="utf-8")
            self.assertIn("lean4", txt)
            self.assertIn("tools/lean4/bin/", txt)

        setup_txt = (REPO_ROOT / "commands" / "setup.md").read_text(encoding="utf-8")
        self.assertIn("uvx lean-lsp-mcp", setup_txt)
        self.assertIn("lean4-skills-preflight", setup_txt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
