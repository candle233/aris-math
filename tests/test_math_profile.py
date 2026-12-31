"""The all profile must track both trees. Archived entries may lack a successor."""
from pathlib import Path

import pytest

from tools.check_compact_uniform import check_axioms

ROOT = Path(__file__).resolve().parents[1]


def rows(filename):
    for line in (ROOT / "tools" / filename).read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            yield line.split("\t")


def test_profile_all_matches_both_inventories():
    active = [name for name, profile, _ in rows("skill-profiles.tsv") if profile != "retired"]
    for tree in ("skills", "skills/skills-codex"):
        assert sorted(active) == sorted(p.parent.name for p in (ROOT / tree).glob("*/SKILL.md"))


def test_retirement_without_replacement():
    archived = {name: target for name, target, mode in rows("retired-skills.tsv") if mode == "archive-only"}
    assert archived["paper-poster"] == "-"
    assert set(archived.values()) == {"-"}


def test_retirement_with_replacement_has_a_live_target():
    live = {name for name, kind, _ in rows("skill-profiles.tsv") if kind != "retired"}
    redirects = {name: target for name, target, mode in rows("retired-skills.tsv") if mode != "archive-only"}
    assert redirects["gemini-search"] == "research-lit"
    assert set(redirects.values()) <= live


def test_compact_uniform_requires_the_named_axioms():
    report = "'ArisAnalysis.compactUniform' depends on axioms: [propext, Classical.choice, Quot.sound]"
    check_axioms(report)
    for bad in ("", report.replace("compactUniform", "wrong"), report[:-1] + ", sorryAx]", report * 2):
        with pytest.raises(ValueError):
            check_axioms(bad)
