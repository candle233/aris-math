#!/usr/bin/env bash
# Keep this verifier standalone for projects that copy just this helper.
# One Python process discovers inputs before reading any artifact, then checks
# all four against that same snapshot. Artifact text never crosses a shell
# delimiter or command-line length boundary.
set -eu
exec python3 -X utf8 - "$@" <<'PYEOF'
"""Verify ARIS paper audits, or inventory the manuscript before review."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from datetime import datetime, timezone

AUDITS = {
    "PROOF_AUDIT.json": "proof-checker",
    "PAPER_CLAIM_AUDIT.json": "paper-claim-audit",
    "CITATION_AUDIT.json": "citation-audit",
    "KILL_ARGUMENT.json": "kill-argument",
}
BLOCKING = ("FAIL", "BLOCKED", "ERROR")
TEX = {".tex", ".ltx", ".texi", ".tikz", ".sty", ".cls"}
SOURCES = TEX | {
    ".bib", ".bbl", ".lean", ".agda", ".v", ".thy", ".smt2",
    ".csv", ".tsv", ".dat", ".qmd",
}
ATTACHMENTS = {
    "appendix", "appendices", "attachment", "attachments", "math",
    "proof", "proofs", "formal", "formalization", "supplement",
    "supplements", "supplementary", "supp", "tables", "table", "generated",
}
# Also catch standalone files such as appendix.pdf and proof-notes.md.
ATTACHMENT_NAME = re.compile(
    r"^(?:appendix|appendices|attachments?|math|proofs?|formal|supplements?|"
    r"supplementary|tables?)(?:[ ._-]|$)", re.I)
SKIP_DIRS = {".aris", ".git", ".svn", ".lake", ".venv", "node_modules", "__pycache__"}
AUX = {
    ".aux", ".log", ".out", ".toc", ".fls", ".fdb_latexmk", ".nav", ".snm",
    ".synctex", ".blg", ".bcf", ".lof", ".lot", ".idx", ".ilg", ".ind",
}
# Literal TeX references supplement the build recorder. No TeX is executed.
REFERENCE = re.compile(
    r"(?<!\\)\\(input|include|subfile|subfileinclude|verbatiminput|lstinputlisting|"
    r"inputminted|(?:sub)?(?:import|includefrom|inputfrom)|includegraphics|includepdf|"
    r"bibliography|addbibresource|pgfplotstableread|csvreader|csvautotabular)\b"
    r"\*?\s*(?:\[[^]]*\]\s*)?(?:\{([^{}]*)\}|(\"[^\"]+\"|[^\s{}]+))?"
    r"(?:\s*\{([^{}]*)\})?"
)
IMPORTS = {"import", "subimport", "includefrom", "subincludefrom", "inputfrom", "subinputfrom"}
GRAPHICS = (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg")


def nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def digest(path):
    if not path.is_file():
        raise FileNotFoundError(path)
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return "sha256:" + sha.hexdigest()


def display(path, root):
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def tex_system_path(path, root):
    # TeX distributions, format caches and system fonts are not manuscript
    # inputs. Keep external project files (e.g. ../results/table.csv).
    if root in path.parents:
        return False
    return bool(re.search(
        r"/(?:texlive|texmf(?:-dist|-var|-config)?|miktex|\.texlive[0-9]+|"
        r"windows/fonts|usr/share/fonts|library/fonts|system/library/fonts)(?:/|$)",
        path.as_posix(), re.I,
    ))


def read_recorder(path, root, issues):
    cwd = root
    inputs = set()
    # A recorder can only add files. It cannot remove a static dependency,
    # authorize a missing file, or silently satisfy a newer dynamic include.
    stamp = path.stat().st_mtime_ns
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        kind, _, raw = line.partition(" ")
        if kind == "PWD":
            cwd = (root / raw.strip('"')).resolve()
        elif kind == "INPUT":
            file = (cwd / raw.strip('"')).resolve()
            if file.suffix.lower() in AUX or tex_system_path(file, root):
                continue
            inputs.add(file)
            if file.is_file() and file.stat().st_mtime_ns > stamp:
                issues.add(f"stale_recorder:{display(path, root)}:{display(file, root)}")
    if not any(root in p.parents and p.suffix.lower() in {".tex", ".ltx", ".texi"} for p in inputs):
        issues.add(f"missing_recorder_source:{display(path, root)}")
    return inputs


def references(source, text, root, recorded, issues):
    # A percent sign escaped by an odd number of slashes is literal.
    text = re.sub(r"(?<!\\)((?:\\\\)*)%[^\n]*", r"\1", text)
    text = re.sub(r"\\begin\{(verbatim\*?|lstlisting|minted|comment)\}.*?\\end\{\1\}",
                  "", text, flags=re.S)
    text = re.sub(r"\\verb\*?([^\sA-Za-z]).*?\1", "", text)
    unresolved, literal = set(), set()
    for match in REFERENCE.finditer(text):
        cmd, braced, plain, second = match.groups()
        name = (braced if braced is not None else plain or "").strip().strip('"')
        if cmd in IMPORTS:
            name = (Path(name) / second).as_posix() if second else ""
        if cmd == "inputminted":
            name = second or ""
        tex = cmd in IMPORTS or cmd in {"input", "include", "subfile", "subfileinclude"}
        for raw in name.split(",") if cmd == "bibliography" else [name]:
            raw = raw.strip()
            if not raw or any(char in raw for char in "\\#$"):
                unresolved.add(f"unresolved_reference:{display(source, root)}:{cmd}:{raw}")
                continue
            suffixes = [""]
            if tex:
                suffixes.append(".tex")
            elif cmd in {"bibliography", "addbibresource"}:
                suffixes.append(".bib")
            elif cmd in {"includegraphics", "includepdf"}:
                suffixes.extend(GRAPHICS)
            options = [(base / (raw + ext)).resolve()
                       for base in (root, source.parent) for ext in suffixes]
            file = next((p for p in options if p.is_file()), None)
            if not file and source in recorded:
                # TeX can resolve via graphicspath, TEXINPUTS, or imports.
                file = next((p for p in recorded if any(
                    p.as_posix().endswith("/" + raw + ext) for ext in suffixes)), None)
            if file is None:
                issues.add(f"missing_reference:{display(source, root)}:{raw}")
                file = options[0]
            literal.add(file)
            yield file, tex

    # A recorder containing only the source and its literal dependencies
    # provides no evidence for a macro-expanded input.
    if not (recorded - literal - {source}):
        issues.update(unresolved)


def discover(root):
    issues = set()
    inputs, sources, recorders = set(), set(), set()
    has_manuscript = False

    def walk_error(error):
        issues.add(f"unreadable_directory:{error.filename}")

    # Keep unlinked appendices, generated tables and formal proofs in scope,
    # even when the renderer ignores them. An empty or forged audit cannot
    # choose the entry point, nor is a previously written manifest trusted.
    for directory, subdirs, files in os.walk(root, onerror=walk_error):
        subdirs[:] = [name for name in subdirs if name not in SKIP_DIRS]
        folder = Path(directory)
        attachment = any(p.lower() in ATTACHMENTS for p in folder.relative_to(root).parts)
        for name in files:
            path = folder / name
            ext = path.suffix.lower()
            if ext == ".fls":
                recorders.add(path)
                continue
            if ext in AUX or name.endswith((".synctex.gz", ".run.xml")):
                continue
            manuscript = name.lower() in {"paper.md", "main.md", "manuscript.md"}
            if manuscript or (ext in {".tex", ".ltx", ".qmd"} and folder == root):
                has_manuscript = True
            standalone = (ATTACHMENT_NAME.match(name) and
                          not name.upper().startswith("PROOF_AUDIT.") and
                          ext in {".md", ".pdf", ".txt", ".json", ".xlsx", ".ipynb", ".nb"})
            if manuscript or ext in SOURCES or attachment or standalone:
                inputs.add(path.resolve())

    # Add uncommon or out-of-tree dependencies under project control.
    extra = root / ".aris" / "audit-inputs.json"
    if extra.exists():
        inputs.add(extra)
        try:
            config = json.loads(extra.read_text(encoding="utf-8-sig"))
            if (not isinstance(config, dict) or not isinstance(config.get("inputs"), list)
                    or not all(nonblank(x) for x in config["inputs"])):
                raise ValueError
            inputs.update((root / item).resolve() for item in config["inputs"])
        except (OSError, ValueError):
            issues.add("invalid_config:.aris/audit-inputs.json")

    builds = []
    for recorder in sorted(recorders):
        try:
            files = read_recorder(recorder, root, issues)
            builds.append(files)
            inputs.update(files)
        except (OSError, ValueError):
            issues.add(f"unreadable_recorder:{display(recorder, root)}")

    pending = [path for path in inputs if path.suffix.lower() in TEX]
    while pending:
        source = pending.pop()
        if source in sources or not source.is_file():
            continue
        sources.add(source)
        try:
            text = source.read_text(encoding="utf-8-sig")
        except (OSError, ValueError):
            issues.add(f"unreadable_source:{display(source, root)}")
            continue
        if source.suffix.lower() in {".tex", ".ltx"} and r"\documentclass" in text:
            has_manuscript = True
        recorded = set().union(*(files for files in builds if source in files))
        for file, tex in references(source, text, root, recorded, issues):
            inputs.add(file)
            if tex or file.suffix.lower() in TEX:
                pending.append(file)
    if not has_manuscript:
        issues.add("missing_manuscript")

    hashes = {}
    for file in sorted(inputs):
        key = display(file, root)
        try:
            hashes[key] = digest(file)
        except OSError:
            issues.add(f"missing_or_unreadable_input:{key}")
    if not hashes:
        issues.add("empty_input_manifest")
    return {
        "source": "recorder+static" if recorders else "static",
        "recorders": sorted(display(path, root) for path in recorders),
        "required_inputs": sorted(display(file, root) for file in inputs),
        "input_hashes": hashes,
        "issues": sorted(issues),
    }


REQUIRED = ["audit_skill","verdict","reason_code","summary",
            "audited_input_hashes","trace_path",
            "reviewer_model","reviewer_reasoning","generated_at"]
ALLOWED_VERDICTS = ["PASS","WARN","FAIL","NOT_APPLICABLE","BLOCKED","ERROR"]
FAMILIES = [
    ("anthropic", ("claude", "opus", "sonnet", "haiku")),
    ("openai", ("gpt", "codex", "oracle", "chatgpt", "o1", "o3", "o4")),
    ("google", ("gemini", "palm", "bard")),
    ("deepseek", ("deepseek",)), ("minimax", ("minimax", "abab")),
    ("moonshot", ("kimi", "moonshot")), ("qwen", ("qwen", "tongyi")),
    ("xai", ("grok",)), ("meta", ("llama",)), ("mistral", ("mistral", "mixtral")),
]
SHORT = {"o1", "o3", "o4"}

def model_family(name):
    name = name.strip().lower() if isinstance(name, str) else ""
    if name == "deterministic" or name.startswith("deterministic:"):
        return "deterministic"
    tokens = set(re.split(r"[^a-z0-9.]+", name))
    found = {
        family for family, needles in FAMILIES
        if any((needle in tokens) if needle in SHORT else (needle in name)
               for needle in needles)
    }
    return next(iter(found)) if len(found) == 1 else "unknown"


def check_metadata(data, expected_skill, issues):
    independence = "legacy-unspecified"
    # Required keys: reviewer_reasoning may be null when the transport cannot
    # report actual effort. Model identities are independently checked below.
    for k in REQUIRED:
        if k not in data:
            issues.append(f"missing_field:{k}")
    if not any(nonblank(data.get(k)) for k in ("thread_id", "agent_id")):
        issues.append("missing_field:thread_id_or_agent_id")

    # Verdict valid
    verdict = data.get("verdict","")
    if verdict not in ALLOWED_VERDICTS:
        issues.append(f"invalid_verdict:{verdict}")

    # audit_skill matches expected
    if data.get("audit_skill") != expected_skill:
        issues.append(f"wrong_audit_skill:{data.get('audit_skill')}_vs_{expected_skill}")

    # Review-independence metadata. Legacy artifacts (with none of the new fields)
    # remain schema-readable but cannot prove independent acceptance, so the aggregate
    # treats them provisional. Any partially-new artifact is invalid: it must retain
    # executor/reviewer provenance and prove its claimed independence.
    new_fields = ("review_independence", "acceptance_status", "executor_model",
                  "executor_family", "reviewer_family")
    if any(k in data for k in new_fields):
        for k in new_fields:
            if not data.get(k):
                issues.append(f"missing_field:{k}")
        independence = data.get("review_independence", "")
        if independence not in ("same-family", "cross-family", "deterministic"):
            issues.append(f"invalid_review_independence:{independence}")
        executor_family = model_family(data.get("executor_model", ""))
        reviewer_family = model_family(data.get("reviewer_model", ""))
        # A deterministic verifier is a process, not a model family, so it may
        # formally accept artifacts produced by tooling whose model family is not
        # known. Same-/cross-family model reviews still fail closed on unknowns.
        if reviewer_family == "unknown" or (
            independence != "deterministic" and executor_family == "unknown"
        ):
            issues.append(
                f"unrecognized_model_family:executor={executor_family},reviewer={reviewer_family}")
        if data.get("executor_family") != executor_family:
            issues.append(f"executor_family_mismatch:{data.get('executor_family')}_vs_{executor_family}")
        if data.get("reviewer_family") != reviewer_family:
            issues.append(f"reviewer_family_mismatch:{data.get('reviewer_family')}_vs_{reviewer_family}")
        if independence == "same-family":
            expected_acceptance = "provisional"
            if executor_family == "deterministic" or reviewer_family == "deterministic" or executor_family != reviewer_family:
                issues.append("same_family_independence_mismatch")
        elif independence == "cross-family":
            expected_acceptance = "accepted"
            if reviewer_family == "deterministic" or executor_family == reviewer_family:
                issues.append("cross_family_independence_mismatch")
        else:
            expected_acceptance = "accepted"
            if reviewer_family != "deterministic":
                issues.append("deterministic_independence_mismatch")
            else:
                # These four audits are SEMANTIC (proof/claims/citations/attack) —
                # a self-reported deterministic label cannot acquit them; only a
                # real cross-family model review can. Whitelist is empty until a
                # genuinely deterministic audit type exists AND binds its report.
                issues.append(
                    f"deterministic_reviewer_not_allowed_for_semantic_audit:{expected_skill}")
        # New routes keep negative/incomplete review outcomes provisional.
        # Older cross-family artifacts used accepted for review evidence even
        # with a negative verdict. Both remain readable for blocking outcomes;
        # neither can bypass the substantive FAIL/ERROR/BLOCKED gate below.
        blocking_cross_family_provisional = (
            independence == "cross-family"
            and verdict in ("FAIL", "ERROR", "BLOCKED")
            and data.get("acceptance_status") == "provisional"
        )
        if data.get("acceptance_status") != expected_acceptance and not blocking_cross_family_provisional:
            issues.append(
                f"acceptance_status_mismatch:{data.get('acceptance_status')}_vs_{expected_acceptance}")

    return verdict, independence


def check_trace(root, trace, manifest, issues):
    if not nonblank(trace):
        issues.append("trace_path_blank")
        return
    path = root / trace
    try:
        if not path.exists():
            issues.append(f"trace_path_missing:{trace}")
            return
        # Empty subdirectories, zero-byte files and whitespace are not traces.
        if path.resolve() in (root, root / ".aris"):
            issues.append(f"trace_path_not_a_trace:{trace}")
            return
        files = path.iterdir() if path.is_dir() else [path]
        for file in files:
            # The manuscript, a saved request and our own reports cannot
            # serve as independent evidence that a review took place.
            file = file.resolve()
            if (file.name in AUDITS or file.name.startswith(".")
                    or display(file, root) in manifest["required_inputs"]
                    or file.name in ("audit-input-manifest.json", "audit-verifier-report.json")
                    or file.name.endswith((".meta.json", ".request.json"))):
                continue
            if file.is_file():
                with file.open("rb") as stream:
                    if any(chunk.strip() for chunk in iter(lambda: stream.read(65536), b"")):
                        return
        issues.append(f"trace_path_empty:{trace}")
    except (ValueError, OSError):
        issues.append(f"trace_path_unreadable:{trace}")


def check_coverage(root, data, manifest, issues):
    def canonical(name):
        # Keep valid entries visible even when another path is malformed.
        if nonblank(name):
            try:
                return display((root / name).resolve(), root)
            except (OSError, ValueError, RuntimeError):
                pass
        issues.append("invalid_input_path")
        return None

    issue_count = len(issues)

    # Hash claims alone are never the denominator. Check every audit separately
    # against discovered inputs plus any additional commitments it made.
    required = set(manifest["required_inputs"])
    hashes = data.get("audited_input_hashes")
    if not isinstance(hashes, dict):
        issues.append("audited_input_hashes_not_dict")
        hashes = {}
    if not hashes:
        issues.append("empty_audited_input_hashes")

    implicit = "audit_scope" not in data
    if implicit:
        # v2 can still be read. Even if completely covered, it is provisional.
        scope = {"required_inputs": list(hashes), "exceptions": {}}
    else:
        scope = data["audit_scope"]
    if not isinstance(scope, dict):
        issues.append("invalid_audit_scope")
        scope = {}
    names = scope.get("required_inputs")
    if not isinstance(names, list) or not names:
        issues.append("invalid_required_inputs")
        names = []
    declared = {canonical(name) for name in names} - {None}
    for name in sorted(required - declared):
        issues.append(f"undeclared_required_input:{name}")
    required.update(declared)

    exceptions = scope.get("exceptions")
    if not isinstance(exceptions, dict):
        issues.append("invalid_scope_exceptions")
        exceptions = {}
    exceptions = {canonical(k): v for k, v in exceptions.items()}
    exceptions.pop(None, None)
    for name, reason in exceptions.items():
        if not nonblank(reason) or name not in declared:
            issues.append(f"invalid_scope_exception:{name}")
        # An explanation preserves useful partial work but grants no waiver.
        issues.append(f"scope_exception:{name}")

    fresh, stale = set(), set()
    for raw, recorded in hashes.items():
        name = canonical(raw)
        if name is None:
            continue
        try:
            actual = manifest["input_hashes"].get(name) or digest(root / name)
        except OSError:
            stale.add(name)
            issues.append(f"stale:{name}:file_gone_or_unreadable")
            continue
        if recorded not in (actual, actual.split(":", 1)[1]):
            stale.add(name)
            issues.append(f"stale:{name}")
        else:
            fresh.add(name)

    covered = (fresh & declared) - stale - exceptions.keys()
    missing = required - covered - stale
    for name in sorted(missing):
        issues.append(f"missing_required_input:{name}")
    incomplete = len(issues) > issue_count or not covered or manifest["issues"]
    return {
        "status": ("partial" if covered else "none") if incomplete else "complete",
        "implicit_scope": implicit,
        "declared_inputs": sorted(declared),
        "required_inputs": sorted(required),
        "covered_inputs": sorted(covered),
        "missing_inputs": sorted(missing),
        "stale_inputs": sorted(stale),
        "exceptions": exceptions,
    }


def verify_one(root, filename, skill, manifest, submission):
    path = root / filename
    issues = []
    row = {
        "audit": skill, "status": "SCHEMA_INVALID", "verdict": "", "stale": False,
        "review_independence": "unavailable", "issues": issues,
        "coverage": {"status": "none", "covered_inputs": [],
                     "missing_inputs": manifest["required_inputs"]},
    }
    if not path.is_file():
        row["status"] = "MISSING" if submission else "MISSING_DRAFT_OK"
        if submission:
            issues.append(f"missing_artifact:{filename}")
        return row
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        issues.append("schema_invalid:cannot_parse_json")
        return row
    if not isinstance(data, dict):
        issues.append("schema_invalid:not_a_json_object")
        return row
    try:
        verdict, independence = check_metadata(data, skill, issues)
        row.update(verdict=verdict, review_independence=independence)
        check_trace(root, data.get("trace_path"), manifest, issues)
        coverage = check_coverage(root, data, manifest, issues)
        row["coverage"] = coverage
        row["stale"] = bool(coverage["stale_inputs"])
        if not verdict:
            row["status"] = "SCHEMA_INVALID"
        elif row["stale"]:
            row["status"] = "STALE"
        elif verdict in BLOCKING:
            row["status"] = "BLOCKING_VERDICT"
        elif coverage["status"] != "complete":
            row["status"] = "INCOMPLETE_COVERAGE"
        else:
            row["status"] = "HAS_ISSUES" if issues else "OK"
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        issues.append(f"schema_invalid:{type(exc).__name__}")
    return row


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(f.name, path)


def main():
    parser = argparse.ArgumentParser(
        prog="verify_paper_audits.sh", description=__doc__, allow_abbrev=False,
        epilog="Defaults to .aris/assurance.txt or draft. Exit 1 blocks submission, "
               "exit 2 indicates usage errors. Exit 0 can still be provisional.")
    parser.add_argument("paper_dir", type=Path)
    parser.add_argument("--assurance", choices=["draft", "submission"])
    parser.add_argument("--json-out", type=Path, help="override the default JSON file in <paper-dir>/.aris")
    parser.add_argument("--manifest-only", action="store_true",
                        help="write audit-input-manifest.json without reading any audits")
    args = parser.parse_args()
    root = args.paper_dir.resolve()
    if not root.is_dir():
        parser.error(f"paper-dir not found: {root}")
    assurance = args.assurance
    settings = root / ".aris" / "assurance.txt"
    if not assurance:
        assurance = settings.read_text(encoding="utf-8-sig").strip() if settings.is_file() else "draft"
    if assurance not in ("draft", "submission"):
        parser.error(f"invalid assurance level: {assurance}")
    try:
        manifest = discover(root)
    except (OSError, ValueError, RuntimeError) as exc:
        # Do not leave an old green report in place on a path/decoding error.
        manifest = {"required_inputs": [], "input_hashes": {}, "recorders": [],
                    "source": "unavailable", "issues": [f"discovery_failed:{type(exc).__name__}"]}
    for issue in manifest["issues"]:
        print(issue, file=sys.stderr)
    if args.manifest_only:
        output = args.json_out or root / ".aris" / "audit-input-manifest.json"
        write_json(output, manifest)
        print(f"Audit input manifest: {output}", file=sys.stderr)
        return int(bool(manifest["issues"]))

    submission = assurance == "submission"
    rows = [verify_one(root, filename, skill, manifest, submission)
            for filename, skill in AUDITS.items()]
    problem = bool(manifest["issues"]) or any(
        row["status"] not in ("OK", "MISSING_DRAFT_OK") for row in rows)
    blocking = submission and problem
    provisional = problem or any(
        row["review_independence"] != "cross-family" or row["coverage"].get("implicit_scope")
        for row in rows)
    overall = "blocked" if blocking else "provisional" if provisional else "accepted"
    output = args.json_out or root / ".aris" / "audit-verifier-report.json"
    write_json(output, {
        "verifier_version": "3", "paper_dir": str(root), "assurance": assurance,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "any_problem": problem, "submission_blocking": blocking, "overall_assurance": overall,
        "input_manifest": manifest, "audits": rows,
    })
    print(f"Audit verifier report ({assurance}): {output}", file=sys.stderr)
    for row in rows:
        print(f"  {row['audit']:<22} status={row['status']:<20} verdict={row['verdict']!r} "
              f"coverage={row['coverage']['status']} independence={row['review_independence']!r} "
              f"stale={row['stale']}", file=sys.stderr)
    print(f"  overall assurance: {overall}", file=sys.stderr)
    return int(blocking)


if __name__ == "__main__":
    sys.exit(main())
PYEOF
