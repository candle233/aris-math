#!/usr/bin/env python3
"""Deterministic journal/venue resolver, scorer, BibTeX tally, and .aris/venue.json guard.

Pure Python 3 standard library. Zero external dependencies.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

CATALOG_PATH = Path(__file__).resolve().parent.parent / "references" / "journals.json"

PREPRINT_MARKERS = (
    "arxiv",
    "preprint",
    "corr",
    "ssrn",
    "biorxiv",
    "medrxiv",
    "openreview",
    "hal-",
    "iacr",
    "research square",
    "techrxiv",
)

PAPER_TYPES = (
    "pure_theory",
    "theory_numerics",
    "theory_empirical",
    "method_empirical",
)

DOMAIN_ALIASES = {
    "opt": "optimization_or",
    "optimization": "optimization_or",
    "or": "optimization_or",
    "optimization_or": "optimization_or",
    "prob": "prob_stoch_finance",
    "probability": "prob_stoch_finance",
    "stoch": "prob_stoch_finance",
    "fin": "prob_stoch_finance",
    "finance": "prob_stoch_finance",
    "mathfin": "prob_stoch_finance",
    "prob_stoch_finance": "prob_stoch_finance",
    "stat": "stat_ml_compmath",
    "stats": "stat_ml_compmath",
    "stat-ml": "stat_ml_compmath",
    "ml-theory": "stat_ml_compmath",
    "compmath": "stat_ml_compmath",
    "numerics": "stat_ml_compmath",
    "stat_ml_compmath": "stat_ml_compmath",
    "analysis": "analysis_pde_pure",
    "pde": "analysis_pde_pure",
    "pure": "analysis_pde_pure",
    "analysis-pde": "analysis_pde_pure",
    "control": "analysis_pde_pure",
    "analysis_pde_pure": "analysis_pde_pure",
    "ml": "ml_conf_ieee",
    "ml_conf": "ml_conf_ieee",
    "ieee": "ml_conf_ieee",
    "ml_conf_ieee": "ml_conf_ieee",
    "general_math": "general_math",
}

EMPIRICAL_COMPAT: dict[str, dict[str, float]] = {
    "pure_theory": {
        "none": 20.0,
        "optional_illustrative": 16.0,
        "expected": 5.0,
        "required": 0.0,
    },
    "theory_numerics": {
        "none": 10.0,
        "optional_illustrative": 20.0,
        "expected": 18.0,
        "required": 7.0,
    },
    "theory_empirical": {
        "none": 4.0,
        "optional_illustrative": 14.0,
        "expected": 20.0,
        "required": 16.0,
    },
    "method_empirical": {
        "none": 0.0,
        "optional_illustrative": 6.0,
        "expected": 16.0,
        "required": 20.0,
    },
}

ADJACENT_DOMAINS: dict[str, set[str]] = {
    "optimization_or": {"stat_ml_compmath"},
    "stat_ml_compmath": {"optimization_or", "ml_conf_ieee", "prob_stoch_finance"},
    "prob_stoch_finance": {"analysis_pde_pure", "stat_ml_compmath"},
    "analysis_pde_pure": {"prob_stoch_finance"},
    "ml_conf_ieee": {"stat_ml_compmath"},
}

STOPWORDS = {
    "a", "an", "and", "of", "on", "in", "for", "to", "the", "with", "via",
    "by", "from", "using", "under", "theory", "methods", "problems", "models",
}


def load_catalog() -> list[dict[str, Any]]:
    with CATALOG_PATH.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError(f"Expected list in {CATALOG_PATH}")
    return data


def normalize_key(text: str) -> str:
    s = re.sub(r"\\[a-zA-Z]+\s*", " ", text)
    s = s.replace("{", "").replace("}", "")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def normalize_domain(raw: str) -> str:
    token = raw.strip().lower().replace(" ", "_")
    return DOMAIN_ALIASES.get(token, token)


def build_alias_index(catalog: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for entry in catalog:
        keys = [entry["code"], entry["full_name"], *entry.get("aliases", [])]
        for key in keys:
            norm = normalize_key(key)
            if norm:
                index[norm] = entry
    return index


def resolve_entry(query: str, index: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    norm = normalize_key(query)
    if not norm:
        return None
    if norm in index:
        return index[norm]
    # Strip leading "the " for journal matching (e.g., "Annals of Probability")
    if norm.startswith("the ") and norm[4:] in index:
        return index[norm[4:]]
    if f"the {norm}" in index:
        return index[f"the {norm}"]
    return None


def is_preprint_venue(raw: str) -> bool:
    norm = normalize_key(raw)
    if not norm:
        return True
    return any(marker in norm for marker in PREPRINT_MARKERS)


def tokenize_keywords(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for val in values:
        for piece in val.split(","):
            norm = normalize_key(piece)
            if norm and norm not in seen:
                seen.add(norm)
                result.append(norm)
    return result


def significant_tokens(phrase: str) -> set[str]:
    return {tok for tok in phrase.split() if len(tok) >= 2 and tok not in STOPWORDS}


def keyword_overlap_score(input_kws: list[str], subtopics: list[str]) -> tuple[float, list[str]]:
    if not input_kws:
        return 0.0, []
    norm_subs = [normalize_key(st) for st in subtopics]
    sub_token_sets = [significant_tokens(st) for st in norm_subs]
    all_sub_tokens: set[str] = set().union(*sub_token_sets) if sub_token_sets else set()

    matched: list[str] = []
    weighted = 0.0
    for kw in input_kws:
        kw_tokens = significant_tokens(kw)
        if not kw_tokens:
            continue
        exact_or_phrase = any(kw == st or kw in st or st in kw for st in norm_subs if st)
        if exact_or_phrase:
            weighted += 1.0
            matched.append(kw)
            continue
        best_jaccard = 0.0
        for st_tokens in sub_token_sets:
            if not st_tokens:
                continue
            inter = len(kw_tokens & st_tokens)
            if inter:
                best_jaccard = max(best_jaccard, inter / len(kw_tokens))
        if best_jaccard >= 0.5:
            weighted += 0.75 * best_jaccard
            matched.append(kw)
        elif kw_tokens & all_sub_tokens:
            weighted += 0.35 * (len(kw_tokens & all_sub_tokens) / len(kw_tokens))
            matched.append(kw)

    denom = float(max(1, min(len(input_kws), 5)))
    score = min(25.0, round(25.0 * (weighted / denom), 2))
    return score, matched


def parse_bib_venues_arg(raw_arg: str | None) -> dict[str, int]:
    if not raw_arg:
        return {}
    p = Path(raw_arg)
    if p.exists() and p.is_file():
        data = json.loads(p.read_text(encoding="utf-8"))
    else:
        data = json.loads(raw_arg)
    if not isinstance(data, dict):
        raise ValueError("--bib-venues-json must decode to a JSON object")
    if "resolved_counts" in data and isinstance(data["resolved_counts"], dict):
        data = data["resolved_counts"]
    counts: dict[str, int] = {}
    for k, v in data.items():
        if isinstance(v, (int, float)) and v > 0 and not is_preprint_venue(str(k)):
            counts[str(k)] = int(v)
    return counts


def _extract_balanced_field(entry_text: str, field_name: str) -> str | None:
    pattern = re.compile(rf"\b{field_name}\s*=\s*", re.IGNORECASE)
    match = pattern.search(entry_text)
    if not match:
        return None
    pos = match.end()
    while pos < len(entry_text) and entry_text[pos].isspace():
        pos += 1
    if pos >= len(entry_text):
        return None
    opener = entry_text[pos]
    if opener == "{":
        depth = 1
        pos += 1
        start = pos
        while pos < len(entry_text) and depth > 0:
            ch = entry_text[pos]
            if ch == "{" and (pos == 0 or entry_text[pos - 1] != "\\"):
                depth += 1
            elif ch == "}" and (pos == 0 or entry_text[pos - 1] != "\\"):
                depth -= 1
                if depth == 0:
                    return entry_text[start:pos].strip()
            pos += 1
        return entry_text[start:].strip()
    if opener == '"':
        pos += 1
        start = pos
        while pos < len(entry_text):
            if entry_text[pos] == '"' and entry_text[pos - 1] != "\\":
                return entry_text[start:pos].strip()
            pos += 1
        return entry_text[start:].strip()
    end_match = re.match(r"([^,\r\n}]+)", entry_text[pos:])
    return end_match.group(1).strip() if end_match else None


def extract_bib_entries(bib_text: str) -> list[str]:
    entries: list[str] = []
    pos = 0
    while True:
        at = bib_text.find("@", pos)
        if at == -1:
            break
        brace = bib_text.find("{", at)
        if brace == -1:
            break
        entry_type = bib_text[at + 1 : brace].strip().lower()
        if entry_type in {"comment", "preamble", "string"}:
            pos = brace + 1
            continue
        depth = 1
        cur = brace + 1
        while cur < len(bib_text) and depth > 0:
            ch = bib_text[cur]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            cur += 1
        entries.append(bib_text[at:cur])
        pos = cur
    return entries


def cmd_list(args: argparse.Namespace) -> int:
    catalog = load_catalog()
    domain_filter = normalize_domain(args.domain) if args.domain else None
    rows = [
        e for e in catalog
        if (args.include_generic or not e.get("is_generic", False))
        and (not domain_filter or e["domain"] == domain_filter)
    ]
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 0
    print(f"{'CODE':<16} {'DOMAIN':<20} {'TIER':<18} {'BLINDING':<13} {'EMPIRICAL':<22} FULL NAME")
    print("-" * 120)
    for e in rows:
        print(
            f"{e['code']:<16} {e['domain']:<20} {e['tier']:<18} "
            f"{e['blinding']:<13} {e['empirical_expectation']:<22} {e['full_name']}"
        )
    print(f"\nTotal: {len(rows)} entries")
    return 0


def cmd_resolve(args: argparse.Namespace) -> int:
    catalog = load_catalog()
    index = build_alias_index(catalog)
    hit = resolve_entry(args.query, index)
    if hit is None:
        print(json.dumps({"resolved": False, "query": args.query, "error": "Unknown venue"}, ensure_ascii=False))
        return 2
    print(json.dumps({"resolved": True, **hit}, indent=2, ensure_ascii=False))
    return 0


def cmd_score(args: argparse.Namespace) -> int:
    catalog = load_catalog()
    index = build_alias_index(catalog)
    paper_type = args.paper_type.strip().lower()
    if paper_type not in EMPIRICAL_COMPAT:
        raise ValueError(f"Unsupported paper_type: {paper_type}")

    domains = [normalize_domain(d) for d in args.domains.split(",") if d.strip()]
    primary_domain = domains[0] if domains else ""
    secondary_domains = set(domains[1:])
    input_kws = tokenize_keywords([args.keywords]) if args.keywords else []

    raw_bib_counts = parse_bib_venues_arg(args.bib_venues_json)
    resolved_bib_counts: Counter[str] = Counter()
    for venue_name, count in raw_bib_counts.items():
        hit = resolve_entry(venue_name, index)
        if hit is not None:
            resolved_bib_counts[hit["code"]] += count
    max_bib_count = max(resolved_bib_counts.values()) if resolved_bib_counts else 0

    scored: list[dict[str, Any]] = []
    for entry in catalog:
        if entry.get("is_generic", False) and not args.include_generic:
            continue
        edom = entry["domain"]
        if primary_domain == edom:
            domain_pts = 35.0
        elif edom in secondary_domains:
            domain_pts = 25.0
        elif primary_domain and edom in ADJACENT_DOMAINS.get(primary_domain, set()):
            domain_pts = 8.0
        elif edom == "general_math" and primary_domain in {
            "optimization_or", "prob_stoch_finance", "stat_ml_compmath", "analysis_pde_pure"
        }:
            domain_pts = 10.0
        else:
            domain_pts = 0.0

        kw_pts, matched_kws = keyword_overlap_score(input_kws, entry.get("subtopics", []))
        emp_pts = EMPIRICAL_COMPAT[paper_type][entry["empirical_expectation"]]

        freq = resolved_bib_counts.get(entry["code"], 0)
        if freq > 0 and max_bib_count > 0:
            bib_pts = round(20.0 * (0.5 * (freq / max_bib_count) + 0.5 * min(1.0, freq / 3.0)), 2)
        else:
            bib_pts = 0.0

        total = round(domain_pts + kw_pts + emp_pts + bib_pts, 2)
        tier = entry["tier"]
        if tier == "flagship":
            bucket = "stretch" if entry["code"] in {"ANNALS", "INVENT", "JAMS", "CPAM", "AOP", "PTRF", "AOS"} else "stretch_or_target"
        elif tier == "top_field":
            bucket = "target"
        else:
            bucket = "safe"

        scored.append({
            "code": entry["code"],
            "full_name": entry["full_name"],
            "domain": edom,
            "tier": tier,
            "suggested_bucket": bucket,
            "total_score": total,
            "breakdown": {
                "domain": domain_pts,
                "keywords": kw_pts,
                "empirical_fit": emp_pts,
                "prior_work_freq": bib_pts,
            },
            "matched_keywords": matched_kws,
            "prior_work_count": freq,
            "blinding": entry["blinding"],
            "template": entry["template"],
            "reviewer_persona": entry["reviewer_persona"],
            "empirical_expectation": entry["empirical_expectation"],
            "page_norm": entry["page_norm"],
        })

    scored.sort(key=lambda r: (-r["total_score"], r["tier"] != "top_field", r["code"]))
    top_rows = scored[: args.top]
    # Assign balanced bucket labels for the top shortlist when buckets span tiers.
    if top_rows:
        for row in top_rows:
            if row["suggested_bucket"] == "stretch_or_target":
                row["suggested_bucket"] = "stretch" if row == top_rows[0] else "target"

    payload = {
        "paper_type": paper_type,
        "domains": domains,
        "keywords": input_kws,
        "bib_resolved_counts": dict(resolved_bib_counts),
        "recommendations": top_rows,
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def cmd_extract_bib_venues(args: argparse.Namespace) -> int:
    catalog = load_catalog()
    index = build_alias_index(catalog)
    resolved_counts: Counter[str] = Counter()
    unresolved_counts: Counter[str] = Counter()
    total_preprints = 0
    total_published = 0

    for bib_file in args.bib_paths:
        text = Path(bib_file).read_text(encoding="utf-8", errors="replace")
        for entry in extract_bib_entries(text):
            raw_venue = _extract_balanced_field(entry, "journal") or _extract_balanced_field(entry, "booktitle")
            if not raw_venue:
                eprint = _extract_balanced_field(entry, "eprint") or _extract_balanced_field(entry, "archiveprefix")
                if eprint:
                    total_preprints += 1
                continue
            if is_preprint_venue(raw_venue):
                total_preprints += 1
                continue
            total_published += 1
            hit = resolve_entry(raw_venue, index)
            if hit is not None:
                resolved_counts[hit["code"]] += 1
            else:
                cleaned = re.sub(r"[{}]", "", raw_venue).strip()
                unresolved_counts[cleaned] += 1

    payload = {
        "resolved_counts": dict(resolved_counts.most_common()),
        "unresolved_counts": dict(unresolved_counts.most_common()),
        "total_published": total_published,
        "total_preprints": total_preprints,
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def cmd_write_choice(args: argparse.Namespace) -> int:
    if not args.confirmed_by_human:
        print(
            json.dumps(
                {
                    "status": "refused",
                    "error": "Refusing to write .aris/venue.json without explicit --confirmed-by-human flag.",
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1

    catalog = load_catalog()
    index = build_alias_index(catalog)
    hit = resolve_entry(args.venue_code, index)

    if hit is not None:
        record = {
            "venue_code": hit["code"],
            "full_name": hit["full_name"],
            "template": hit["template"],
            "blinding": hit["blinding"],
            "reviewer_persona": hit["reviewer_persona"],
            "page_limit_hard": hit["page_limit_hard"],
            "refs_in_limit": hit["refs_in_limit"],
            "confirmed_by_human": True,
            "confirmed_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "rationale": args.rationale or "",
        }
    else:
        if not (args.custom_name and args.template):
            print(
                json.dumps(
                    {
                        "status": "error",
                        "error": f"Unknown venue code '{args.venue_code}'. Pass --custom-name and --template for a custom journal.",
                    },
                    ensure_ascii=False,
                ),
                file=sys.stderr,
            )
            return 2
        record = {
            "venue_code": args.venue_code.upper(),
            "full_name": args.custom_name,
            "template": args.template,
            "blinding": args.blinding,
            "reviewer_persona": args.reviewer_persona,
            "page_limit_hard": None,
            "refs_in_limit": False,
            "confirmed_by_human": True,
            "confirmed_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "rationale": args.rationale or "",
        }

    out_path = Path(args.project_root) / ".aris" / "venue.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"status": "written", "path": str(out_path), **record}, indent=2, ensure_ascii=False))
    return 0


def cmd_read_choice(args: argparse.Namespace) -> int:
    venue_file = Path(args.project_root) / ".aris" / "venue.json"
    if not venue_file.is_file():
        print(json.dumps({"status": "unset"}, ensure_ascii=False))
        return 0
    data = json.loads(venue_file.read_text(encoding="utf-8"))
    print(json.dumps({"status": "set", **data}, indent=2, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ARIS Math venue catalog, matcher, and .aris/venue.json manager.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="List catalogued journals/venues.")
    p_list.add_argument("--domain", help="Filter by domain (or short alias like opt, prob, fin, stat-ml, analysis-pde).")
    p_list.add_argument("--include-generic", action="store_true", help="Include publisher-family generic codes.")
    p_list.add_argument("--json", action="store_true", help="Output JSON.")
    p_list.set_defaults(func=cmd_list)

    p_res = sub.add_parser("resolve", help="Resolve a venue code, abbreviation, or full name.")
    p_res.add_argument("query", help="Venue query string.")
    p_res.set_defaults(func=cmd_resolve)

    p_score = sub.add_parser("score", help="Deterministically score journals against a paper profile.")
    p_score.add_argument("--paper-type", required=True, choices=PAPER_TYPES)
    p_score.add_argument("--domains", required=True, help="Comma-separated domains (primary first).")
    p_score.add_argument("--keywords", default="", help="Comma-separated technical keywords.")
    p_score.add_argument("--bib-venues-json", default=None, help="Path or inline JSON dict of prior-work venue counts.")
    p_score.add_argument("--top", type=int, default=8, help="Number of top candidates to return.")
    p_score.add_argument("--include-generic", action="store_true", help="Include generic publisher codes.")
    p_score.set_defaults(func=cmd_score)

    p_bib = sub.add_parser("extract-bib-venues", help="Extract and resolve refereed venues from .bib files.")
    p_bib.add_argument("bib_paths", nargs="+", help="One or more .bib file paths.")
    p_bib.set_defaults(func=cmd_extract_bib_venues)

    p_write = sub.add_parser("write-choice", help="Persist a human-confirmed venue to <project-root>/.aris/venue.json.")
    p_write.add_argument("project_root", help="Project directory path.")
    p_write.add_argument("venue_code", help="Canonical venue code or custom tag.")
    p_write.add_argument("--rationale", default="", help="Selection rationale.")
    p_write.add_argument("--confirmed-by-human", action="store_true", help="Required guard confirming user approval.")
    p_write.add_argument("--custom-name", default=None, help="Full name if venue_code is not in journals.json.")
    p_write.add_argument("--template", default=None, help="Template filename if venue_code is not in journals.json.")
    p_write.add_argument("--blinding", default="single-blind", choices=("single-blind", "double-blind"))
    p_write.add_argument(
        "--reviewer-persona",
        default="analysis_pde_pure",
        choices=("analysis_pde_pure", "optimization_or", "prob_stoch_finance", "stat_ml_compmath", "ml_conf_ieee"),
    )
    p_write.set_defaults(func=cmd_write_choice)

    p_read = sub.add_parser("read-choice", help="Read <project-root>/.aris/venue.json if present.")
    p_read.add_argument("project_root", help="Project directory path.")
    p_read.set_defaults(func=cmd_read_choice)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
