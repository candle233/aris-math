"""Tests for /venue-match catalog, CLI, .aris/venue.json guard, templates, and cx_verify aliases."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
MAIN_VM = REPO_ROOT / "skills" / "venue-match" / "scripts" / "venue_match.py"
MAIN_JOURNALS = REPO_ROOT / "skills" / "venue-match" / "references" / "journals.json"
CODEX_JOURNALS = REPO_ROOT / "skills" / "skills-codex" / "venue-match" / "references" / "journals.json"
MAIN_TEMPLATES = REPO_ROOT / "skills" / "paper-write" / "templates"
CODEX_TEMPLATES = REPO_ROOT / "skills" / "skills-codex" / "paper-write" / "templates"
MAIN_CX = REPO_ROOT / "skills" / "citation-crosscheck" / "scripts" / "cx_verify.py"
CODEX_CX = REPO_ROOT / "skills" / "skills-codex" / "citation-crosscheck" / "scripts" / "cx_verify.py"

VALID_PERSONAS = {
    "analysis_pde_pure",
    "optimization_or",
    "prob_stoch_finance",
    "stat_ml_compmath",
    "ml_conf_ieee",
}


def _run_vm(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(MAIN_VM), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _load_cx(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_journals_json_parity_and_schema() -> None:
    assert MAIN_JOURNALS.read_bytes() == CODEX_JOURNALS.read_bytes()
    rows = json.loads(MAIN_JOURNALS.read_text(encoding="utf-8"))
    codes = [r["code"] for r in rows]
    assert len(codes) == len(set(codes))
    assert len(rows) == 48

    named_math = [r for r in rows if not r["is_generic"] and r["domain"] != "ml_conf_ieee"]
    generics_math = [r for r in rows if r["is_generic"] and r["domain"] != "ml_conf_ieee"]
    ml_ieee = [r for r in rows if r["domain"] == "ml_conf_ieee"]
    assert len(named_math) == 33
    assert len(generics_math) == 6
    assert len(ml_ieee) == 9

    for row in rows:
        assert row["reviewer_persona"] in VALID_PERSONAS
        assert row["blinding"] in {"single-blind", "double-blind"}
        tpl = row["template"]
        if tpl is not None:
            assert (MAIN_TEMPLATES / tpl).is_file(), f"missing mainline template {tpl}"
            codex_alt = tpl.replace("2025", "2026")
            assert (CODEX_TEMPLATES / tpl).is_file() or (CODEX_TEMPLATES / codex_alt).is_file(), (
                f"missing codex template {tpl} (or {codex_alt})"
            )


def test_class_collision_guards_in_templates() -> None:
    for tpl_dir in (MAIN_TEMPLATES, CODEX_TEMPLATES):
        for fname in ("siam_journal.tex", "jmlr.tex"):
            lines = (tpl_dir / fname).read_text(encoding="utf-8").splitlines()
            active = [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("%")]
            assert not any("amsthm" in ln for ln in active), f"{tpl_dir / fname} loads amsthm"


def test_venue_match_list_and_resolve() -> None:
    res = _run_vm("list", "--json")
    assert res.returncode == 0
    rows = json.loads(res.stdout)
    assert len(rows) == 39  # 33 named math + 6 non-generic ML conferences

    cases = [
        ("SIOPT", "SIOPT"),
        ("SIAM J. Optim.", "SIOPT"),
        ("Mathematical Programming", "MATHPROG"),
        ("Finance & Stochastics", "FINSTOCH"),
        ("AoP", "AOP"),
        ("JMLR", "JMLR"),
        ("OR", "OR"),
        ("CPAM", "CPAM"),
        ("NeurIPS", "NeurIPS"),
    ]
    for query, expected in cases:
        r = _run_vm("resolve", query)
        assert r.returncode == 0, r.stderr
        assert json.loads(r.stdout)["code"] == expected

    bad = _run_vm("resolve", "Nonexistent Journal XYZ")
    assert bad.returncode == 2


@pytest.mark.parametrize(
    ("paper_type", "domains", "keywords", "expected_overlap", "forbidden"),
    [
        (
            "pure_theory",
            "analysis_pde_pure",
            "PDE,regularity,optimal transport,calculus of variations",
            {"SIMA", "ARMA", "CVPDE", "CPAM", "JFA"},
            {"ICLR", "NeurIPS", "ICML", "CVPR", "ACL", "AAAI"},
        ),
        (
            "theory_numerics",
            "optimization_or",
            "first-order methods,nonconvex optimization,convergence rate,proximal,KL property",
            {"SIOPT", "MATHPROG", "COAP", "JOTA"},
            {"CVPR", "ACL", "INVENT", "ANNALS"},
        ),
        (
            "pure_theory",
            "prob_stoch_finance",
            "martingale optimal transport,no-arbitrage,BSDE,stochastic control,hedging",
            {"FINSTOCH", "SIFIN", "MATHFIN", "AAP", "SPA"},
            {"ICLR", "CVPR", "ACL", "COAP"},
        ),
        (
            "method_empirical",
            "ml_conf_ieee,stat_ml_compmath",
            "LLM,diffusion models,deep learning,benchmarks",
            {"ICLR", "NeurIPS", "ICML", "TMLR", "JMLR"},
            {"ANNALS", "INVENT", "JFA", "CPAM", "AOP"},
        ),
    ],
)
def test_venue_match_score_profiles(
    paper_type: str,
    domains: str,
    keywords: str,
    expected_overlap: set[str],
    forbidden: set[str],
) -> None:
    res = _run_vm(
        "score",
        "--paper-type", paper_type,
        "--domains", domains,
        "--keywords", keywords,
        "--top", "5",
    )
    assert res.returncode == 0, res.stderr
    top_codes = [row["code"] for row in json.loads(res.stdout)["recommendations"]]
    assert len(set(top_codes) & expected_overlap) >= 3
    assert set(top_codes).isdisjoint(forbidden)


def test_extract_bib_venues_and_human_confirmation_guard(tmp_path: Path) -> None:
    bib = tmp_path / "refs.bib"
    bib.write_text(
        "@article{a, journal={{SIAM} Journal on {O}ptimization}, year={2024}}\n"
        '@article{b, journal="Math. Program.", year={2023}}\n'
        "@article{c, journal={Finance & Stochastics}, year={2025}}\n"
        "@article{p1, journal={arXiv preprint arXiv:2501.00001}, year={2025}}\n"
        "@misc{p2, eprint={2502.12345}, archivePrefix={arXiv}, year={2025}}\n"
        "@article{u, journal={Journal of Niche Theory}, year={2022}}\n",
        encoding="utf-8",
    )
    r_bib = _run_vm("extract-bib-venues", str(bib))
    assert r_bib.returncode == 0, r_bib.stderr
    out = json.loads(r_bib.stdout)
    assert out["total_published"] == 4
    assert out["total_preprints"] == 2
    assert out["resolved_counts"] == {"SIOPT": 1, "MATHPROG": 1, "FINSTOCH": 1}
    assert out["unresolved_counts"] == {"Journal of Niche Theory": 1}

    proj = tmp_path / "proj"
    proj.mkdir()
    refused = _run_vm("write-choice", str(proj), "SIOPT", "--rationale", "test")
    assert refused.returncode == 1
    assert not (proj / ".aris" / "venue.json").exists()

    ok = _run_vm("write-choice", str(proj), "SIOPT", "--confirmed-by-human", "--rationale", "Approved")
    assert ok.returncode == 0, ok.stderr
    read = _run_vm("read-choice", str(proj))
    assert read.returncode == 0
    saved = json.loads(read.stdout)
    assert saved["venue_code"] == "SIOPT"
    assert saved["confirmed_by_human"] is True


@pytest.mark.parametrize(("path", "mod_name"), [(MAIN_CX, "cx_main"), (CODEX_CX, "cx_codex")])
def test_cx_verify_math_venue_aliases(path: Path, mod_name: str) -> None:
    cx = _load_cx(path, mod_name)
    seen: dict[str, int] = {}
    for idx, cls in enumerate(cx.VENUE_ALIASES):
        for alias in cls:
            assert alias == cx.norm_text(alias), f"unnormalized alias: {alias!r}"
            assert alias not in seen, f"overlapping alias: {alias!r}"
            seen[alias] = idx

    assert cx.venue_class("SIAM J. Optim.") == cx.venue_class("SIAM Journal on Optimization")
    assert cx.venue_class("Math. Program.") == cx.venue_class("Mathematical Programming")
    assert cx.venue_class("Finance & Stochastics") == cx.venue_class("Finance and Stochastics")
    assert cx.venue_class("Ann. Probab.") == cx.venue_class("The Annals of Probability")
    assert cx.venue_class("Comm. Pure Appl. Math.") == cx.venue_class("Communications on Pure and Applied Mathematics")
    assert cx.venue_class("SIAM J. Optim.") != cx.venue_class("SIAM J. Math. Anal.")
    assert cx.venue_class("Operations Research") != cx.venue_class("Mathematics of Operations Research")
