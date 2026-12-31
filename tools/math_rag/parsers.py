"""Math-object-level parsers for LaTeX, PDF (PyMuPDF/pypdf/pdfplumber + MinerU/Docling), and Markdown."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .schema import (
    DocumentRecord,
    EdgeRecord,
    MathObjectRecord,
    PageRecord,
    condition_name,
    extract_conditions,
    extract_formula_segments,
    extract_formula_tokens,
    extract_quantifiers,
    normalize_statement,
    normalize_whitespace,
    sha256_bytes,
    sha256_text,
)

# Canonical mapping of environment / heading prefixes to OBJECT_TYPES
ENV_TYPE_MAP: dict[str, str] = {
    "definition": "definition",
    "defn": "definition",
    "def": "definition",
    "assumption": "assumption",
    "assump": "assumption",
    "hypothesis": "assumption",
    "standingassumption": "assumption",
    "lemma": "lemma",
    "lem": "lemma",
    "theorem": "theorem",
    "thm": "theorem",
    "proposition": "proposition",
    "prop": "proposition",
    "corollary": "corollary",
    "cor": "corollary",
    "proof": "proof",
    "remark": "remark",
    "rem": "remark",
    "note": "remark",
    "example": "example",
    "ex": "example",
    "counterexample": "counterexample",
    "cex": "counterexample",
    # Chinese labels
    "定义": "definition",
    "假设": "assumption",
    "引理": "lemma",
    "定理": "theorem",
    "命题": "proposition",
    "推论": "corollary",
    "证明": "proof",
    "注": "remark",
    "注记": "remark",
    "例": "example",
    "反例": "counterexample",
}

TYPE_ABBREV: dict[str, str] = {
    "definition": "DEF",
    "assumption": "ASM",
    "lemma": "LEM",
    "theorem": "THM",
    "proposition": "PRP",
    "corollary": "COR",
    "proof": "PRF",
    "remark": "RMK",
    "example": "EXM",
    "counterexample": "CEX",
    "section": "SEC",
}


def make_doc_id(path: Path, explicit_doc_id: str | None = None) -> str:
    if explicit_doc_id:
        cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", explicit_doc_id.strip()).strip("-")
        if cleaned:
            return cleaned.upper()
    stem = re.sub(r"[^A-Za-z0-9]+", "-", path.stem).strip("-").upper()
    stem = (stem[:20] or "DOC").strip("-")
    short = sha256_text(str(path.resolve()))[:6].upper()
    return f"{stem}-{short}"


def _build_object(
    *,
    doc_id: str,
    seq: int,
    obj_type: str,
    title: str,
    number: str | None,
    label: str | None,
    chapter: str | None,
    domains: list[str],
    pdf_page: int | None,
    pdf_page_end: int | None,
    printed_page: str | None,
    line_start: int | None,
    line_end: int | None,
    original_text: str,
    latex_text: str | None = None,
    raw_refs: list[str] | None = None,
    header_end: int = 0,
) -> MathObjectRecord:
    abbr = TYPE_ABBREV.get(obj_type, "OBJ")
    obj_id = f"{doc_id}-{abbr}-{seq:04d}"
    orig = original_text.strip()
    ltx = (latex_text if latex_text is not None else orig).strip()
    norm = normalize_statement(orig)
    assumptions, conclusions, conditions = extract_conditions(orig, obj_type, header_end=header_end)
    predicates = list(dict.fromkeys(
        condition_name(c) for c in conditions if c["role"] == "premise" and not c["ambiguous"]
    ))
    quantifiers = extract_quantifiers(orig)
    formula_tokens = extract_formula_tokens(ltx or orig)
    return MathObjectRecord(
        id=obj_id,
        doc_id=doc_id,
        obj_type=obj_type,
        title=normalize_whitespace(title),
        number=number.strip() if number else None,
        label=label.strip() if label else None,
        chapter=chapter.strip() if chapter else None,
        domains=list(domains),
        pdf_page=pdf_page,
        pdf_page_end=pdf_page_end or pdf_page,
        printed_page=printed_page,
        line_start=line_start,
        line_end=line_end,
        original_text=orig,
        latex_text=ltx,
        normalized_text=norm,
        assumptions=assumptions,
        predicates=predicates,
        conditions=conditions,
        conclusions=conclusions,
        quantifiers=quantifiers,
        formula_tokens=formula_tokens,
        dependencies=sorted(set(raw_refs or [])),
    )


def _link_objects_and_edges(objects: list[MathObjectRecord]) -> list[EdgeRecord]:
    """Resolve label/number references and attach proofs, remarks, and counterexamples."""
    edges: list[EdgeRecord] = []
    by_label: dict[str, MathObjectRecord | None] = {}
    by_number: dict[tuple[str, str], MathObjectRecord | None] = {}
    for obj in objects:
        # Duplicate labels or printed numbers are ambiguous, never pick the last occurrence.
        if obj.label:
            by_label[obj.label] = obj if obj.label not in by_label else None
        if obj.number:
            key = (obj.obj_type, obj.number.lower())
            by_number[key] = obj if key not in by_number else None

    cite_re = re.compile(
        r"\b(Definition|Assumption|Lemma|Theorem|Proposition|Corollary|Remark|Example|Counterexample)"
        r"[\s~]+([A-Z]?\d+(?:\.\d+)*[a-z]?)\b", re.I,
    )
    claim_types = ("theorem", "lemma", "proposition", "corollary")
    proof_header = re.compile(
        r"(?:proof\s+of\s+)?(?:(theorem|lemma|proposition|corollary)[\s~]+)?"
        r"(?:\\(?:ref|cref|autoref)\{([^}]+)\}|([A-Z]?\d+(?:\.\d+)*[a-z]?))\.?", re.I
    )
    prev_claim: MathObjectRecord | None = None
    for obj in objects:
        owner = None
        if obj.obj_type == "proof":
            heading = proof_header.fullmatch(obj.title)
            if heading:
                kind, label, number = heading.groups()
                if label:
                    owner = by_label.get(label.strip())
                elif kind:
                    owner = by_number.get((kind.lower(), number.lower()))
                if owner and owner.obj_type in claim_types and (not kind or kind.lower() == owner.obj_type):
                    edges.append(EdgeRecord(obj.id, owner.id, "proves", "explicit proof heading"))
                    owner.proof_refs.append(obj.id)
                else:
                    owner = None

        refs = [(by_label.get(ref), f"ref:{ref}") for ref in obj.dependencies]
        for m in cite_re.finditer(obj.title + " " + obj.original_text):
            kind = ENV_TYPE_MAP[m.group(1).lower()]
            num = m.group(2).lower()
            refs.append((by_number.get((kind, num)), f"cite:{kind} {num}"))

        resolved_deps: set[str] = set()
        for target, note in refs:
            if target is None or target is owner or target.id == obj.id:
                continue
            resolved_deps.add(target.id)
            edge_type = "references" if note.startswith("ref:") else "depends_on"
            if obj.obj_type == "counterexample":
                edge_type = "boundary_for"
                if obj.id not in target.counterexample_refs:
                    target.counterexample_refs.append(obj.id)
            elif obj.obj_type == "remark":
                edge_type = "explains"
            edges.append(EdgeRecord(obj.id, target.id, edge_type, note))

        if obj.obj_type == "remark" and not resolved_deps and prev_claim:
            resolved_deps.add(prev_claim.id)
            edges.append(EdgeRecord(obj.id, prev_claim.id, "explains", "adjacent"))
        obj.dependencies = sorted(resolved_deps)
        if obj.obj_type in (*claim_types, "definition", "assumption"):
            prev_claim = obj

    # Deduplicate edges
    seen: set[tuple[str, str, str]] = set()
    uniq_edges: list[EdgeRecord] = []
    for e in edges:
        key = (e.src_id, e.dst_id, e.edge_type)
        if key not in seen:
            seen.add(key)
            uniq_edges.append(e)
    return uniq_edges


def parse_latex_file(
    path: Path,
    *,
    doc_id: str | None = None,
    title: str | None = None,
    authors: list[str] | None = None,
    year: int | None = None,
    edition: str | None = None,
    domains: list[str] | None = None,
) -> tuple[DocumentRecord, list[PageRecord], list[MathObjectRecord], list[EdgeRecord]]:
    raw_bytes = path.read_bytes()
    text = raw_bytes.decode("utf-8", errors="replace")
    did = make_doc_id(path, doc_id)

    # Extract title / author from preamble if omitted
    if not title:
        m = re.search(r"\\title(?:\[[^\]]*\])?\{([^}]*)\}", text)
        title = normalize_statement(m.group(1)) if m else path.stem
    if not authors:
        m = re.search(r"\\author\{([^}]*)\}", text)
        authors = [a.strip() for a in re.split(r"\\and|,|;", m.group(1)) if a.strip()] if m else []

    # Discover custom \newtheorem{env}[...]{DisplayName}
    env_map = dict(ENV_TYPE_MAP)
    sorted_type_keys = sorted(ENV_TYPE_MAP.items(), key=lambda kv: len(kv[0]), reverse=True)
    for m in re.finditer(r"\\newtheorem\*?\{([A-Za-z0-9_]+)\}(?:\[[^\]]*\])?\{([^}]*)\}", text):
        env_name = m.group(1).strip().lower()
        disp = m.group(2).strip().lower()
        for k, v in sorted_type_keys:
            if k == disp or re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", disp):
                env_map[env_name] = v
                break

    # Precompute line-start offsets
    line_offsets = [0]
    for idx, ch in enumerate(text):
        if ch == "\n":
            line_offsets.append(idx + 1)

    def offset_to_line(pos: int) -> int:
        lo, hi = 0, len(line_offsets) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if line_offsets[mid] <= pos:
                lo = mid + 1
            else:
                hi = mid - 1
        return hi + 1

    # Track chapters/sections by offset
    headings: list[tuple[int, str]] = []
    for m in re.finditer(r"\\(chapter|section|subsection)\*?\{([^}]*)\}", text):
        headings.append((m.start(), normalize_statement(m.group(2))))

    def current_chapter(pos: int) -> str | None:
        cur: str | None = None
        for hpos, htxt in headings:
            if hpos <= pos:
                cur = htxt
            else:
                break
        return cur

    # Extract environments
    env_names_re = "|".join(re.escape(k) for k in sorted(env_map.keys(), key=len, reverse=True))
    env_re = re.compile(
        rf"\\begin\{{(?P<env>{env_names_re})\*?\}}(?:\[(?P<opt>[^\]]*)\])?(?P<body>.*?)\\end\{{(?P=env)\*?\}}",
        re.DOTALL | re.IGNORECASE,
    )

    objects: list[MathObjectRecord] = []
    seq = 0
    counters: dict[str, int] = {}
    for m in env_re.finditer(text):
        env = m.group("env").lower()
        obj_type = env_map.get(env)
        if not obj_type:
            continue
        seq += 1
        counters[obj_type] = counters.get(obj_type, 0) + 1
        opt_title = (m.group("opt") or "").strip()
        body = m.group("body").strip()
        label_m = re.search(r"\\label\{([^}]*)\}", body)
        label = label_m.group(1).strip() if label_m else None
        refs = re.findall(r"\\(?:ref|eqref|cref|Cref|autoref)\{([^}]*)\}", (opt_title + " " + body))
        num_m = re.search(r"\b(\d+(?:\.\d+)*)\b", opt_title)
        number = num_m.group(1) if num_m else str(counters[obj_type])
        line_start = offset_to_line(m.start())
        line_end = offset_to_line(m.end())
        obj = _build_object(
            doc_id=did,
            seq=seq,
            obj_type=obj_type,
            title=opt_title or f"{obj_type.capitalize()} {number}",
            number=number,
            label=label,
            chapter=current_chapter(m.start()),
            domains=domains or [],
            pdf_page=None,
            pdf_page_end=None,
            printed_page=None,
            line_start=line_start,
            line_end=line_end,
            original_text=body,
            latex_text=body,
            raw_refs=refs,
        )
        objects.append(obj)

    # Fallback: if no theorem environments found, index by section
    if not objects:
        sec_parts = re.split(r"(?=\\(?:chapter|section|subsection)\*?\{)", text)
        for part in sec_parts:
            part_s = part.strip()
            if len(part_s) < 30:
                continue
            seq += 1
            hm = re.match(r"\\(?:chapter|section|subsection)\*?\{([^}]*)\}", part_s)
            sec_title = normalize_statement(hm.group(1)) if hm else f"Section {seq}"
            objects.append(
                _build_object(
                    doc_id=did,
                    seq=seq,
                    obj_type="section",
                    title=sec_title,
                    number=str(seq),
                    label=None,
                    chapter=sec_title,
                    domains=domains or [],
                    pdf_page=None,
                    pdf_page_end=None,
                    printed_page=None,
                    line_start=1,
                    line_end=len(line_offsets),
                    original_text=part_s,
                    latex_text=part_s,
                )
            )

    edges = _link_objects_and_edges(objects)
    doc = DocumentRecord(
        doc_id=did,
        source_type="latex",
        source_path=str(path.resolve()),
        sha256=sha256_bytes(raw_bytes),
        title=title or path.stem,
        authors=authors or [],
        year=year,
        edition=edition,
        domains=domains or [],
        page_count=1,
        pages_parsed=1,
        truncated=False,
        parser_used="latex-native",
    )
    pages = [PageRecord(pdf_page=1, printed_page="1", text=text, sha256=sha256_text(text))]
    return doc, pages, objects, edges


# Math-object block header pattern shared by PDF text and Markdown textbooks/papers.
TEXT_HEADER_RE = re.compile(
    r"(?m)^[ \t]*(?:\*{1,2}|#{1,6}\s+|>\s*\[!)?(?P<kind>"
    r"Definition|Assumption|Hypothesis|Lemma|Theorem|Proposition|Corollary|Proof|Remark|Example|Counterexample"
    r"|定义|假设|引理|定理|命题|推论|证明|注记|反例"
    r")(?:\])?(?:[ \t]+(?P<num>[A-Z]?\d+(?:\.\d+)*[a-z]?))?"
    r"(?:[ \t]*[\(\[（](?P<title>[^)\]）]{1,140})[\)\]）])?"
    r"(?:[ \t]*\*{0,2}[ \t]*[:.。]?)(?P<rest>.*)$",
    re.IGNORECASE,
)


def _detect_printed_page(page_text: str) -> str | None:
    lines = [ln.strip() for ln in (page_text or "").splitlines() if ln.strip()]
    if not lines:
        return None
    for candidate in (lines[0], lines[-1]):
        if re.fullmatch(r"(?:[ivxlcdm]+|\d{1,4})", candidate, re.IGNORECASE):
            return candidate
    return None


def _segment_paged_text(
    pages: list[PageRecord],
    *,
    doc_id: str,
    domains: list[str],
) -> tuple[list[MathObjectRecord], list[EdgeRecord]]:
    """Segment multi-page textbook/paper text into math objects with exact page spans."""
    # Concatenate pages with synthetic page markers so cross-page theorems remain intact.
    chunks: list[str] = []
    page_spans: list[tuple[int, int, int, str | None]] = []  # (start_off, end_off, pdf_page, printed_page)
    cursor = 0
    for p in pages:
        txt = (p.text or "").replace("\r\n", "\n")
        start = cursor
        chunks.append(txt + "\n\n")
        cursor += len(txt) + 2
        page_spans.append((start, cursor, p.pdf_page, p.printed_page))
    full_text = "".join(chunks)

    def offset_to_page(pos: int) -> tuple[int, str | None]:
        for s, e, pno, pprinted in page_spans:
            if s <= pos < e:
                return pno, pprinted
        if page_spans:
            return page_spans[-1][2], page_spans[-1][3]
        return 1, None

    # Track chapter/section headings across pages
    chap_re = re.compile(r"(?m)^[ \t]*(?:#{1,3}\s+|Chapter\s+\d+[:.\s]+|Section\s+\d+(?:\.\d+)*[:.\s]+|第[一二三四五六七八九十\d]+[章节]\s*)(.+)$")
    chapters: list[tuple[int, str]] = [(m.start(), normalize_whitespace(m.group(0))) for m in chap_re.finditer(full_text)]

    def current_chapter(pos: int) -> str | None:
        cur: str | None = None
        for cpos, ctxt in chapters:
            if cpos <= pos:
                cur = ctxt
            else:
                break
        return cur

    matches = list(TEXT_HEADER_RE.finditer(full_text))
    objects: list[MathObjectRecord] = []
    seq = 0
    for idx, m in enumerate(matches):
        kind_raw = m.group("kind").strip()
        obj_type = ENV_TYPE_MAP.get(kind_raw.lower()) or ENV_TYPE_MAP.get(kind_raw)
        if not obj_type:
            continue
        start = m.start() + len(m.group()) - len(m.group().lstrip(" \t"))
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(full_text)
        # Bound non-proof blocks cleanly if a huge trailing prose section follows (e.g. next chapter)
        block = full_text[start:end].strip()
        # Trim block at next major chapter heading if present inside
        chap_split = re.search(r"\n(?:#{1,2}\s+|Chapter\s+\d+\b)", block)
        if chap_split and chap_split.start() > 20:
            block = block[: chap_split.start()].strip()
            end = start + chap_split.start()

        # Trim proof end at QED marker if followed by unrelated prose
        if obj_type == "proof":
            qed = re.search(r"(?:\\qed|□|■|Q\.E\.D\.)", block)
            if qed:
                block = block[: qed.end()].strip()
                end = start + qed.end()

        num = (m.group("num") or "").strip() or None
        opt_title = (m.group("title") or "").strip()
        if not opt_title and obj_type == "proof":
            rest_head = (m.group("rest") or "").strip()
            of_m = re.match(r"(?i)^of\s+([A-Za-z]+\s+[A-Z]?\d+(?:\.\d+)*)", rest_head)
            if of_m:
                opt_title = f"Proof of {of_m.group(1)}"
        if not opt_title:
            opt_title = f"{kind_raw} {num}".strip() if num else kind_raw

        end = start + len(block)
        p_start, printed_start = offset_to_page(start)
        p_end, _ = offset_to_page(max(start, end - 1))
        seq += 1
        objects.append(
            _build_object(
                doc_id=doc_id,
                seq=seq,
                obj_type=obj_type,
                title=opt_title,
                number=num,
                label=None,
                chapter=current_chapter(start),
                domains=domains,
                pdf_page=p_start,
                pdf_page_end=p_end,
                printed_page=printed_start,
                line_start=None,
                line_end=None,
                original_text=block,
                header_end=m.start("rest") - start,
                latex_text=" ; ".join(extract_formula_segments(block)) or block,
            )
        )

    # Fallback: index page-level sections when no explicit theorem headers matched
    if not objects:
        for p in pages:
            txt = p.text.strip()
            if not txt:
                continue
            seq += 1
            first_line = txt.splitlines()[0][:100]
            objects.append(
                _build_object(
                    doc_id=doc_id,
                    seq=seq,
                    obj_type="section",
                    title=first_line or f"Page {p.pdf_page}",
                    number=str(p.pdf_page),
                    label=None,
                    chapter=current_chapter(0),
                    domains=domains,
                    pdf_page=p.pdf_page,
                    pdf_page_end=p.pdf_page,
                    printed_page=p.printed_page,
                    line_start=None,
                    line_end=None,
                    original_text=txt,
                    latex_text=" ; ".join(extract_formula_segments(txt)) or txt,
                )
            )

    edges = _link_objects_and_edges(objects)
    return objects, edges


def parse_markdown_file(
    path: Path,
    *,
    doc_id: str | None = None,
    title: str | None = None,
    authors: list[str] | None = None,
    year: int | None = None,
    edition: str | None = None,
    domains: list[str] | None = None,
) -> tuple[DocumentRecord, list[PageRecord], list[MathObjectRecord], list[EdgeRecord]]:
    raw_bytes = path.read_bytes()
    text = raw_bytes.decode("utf-8", errors="replace")
    did = make_doc_id(path, doc_id)

    # Strip optional YAML frontmatter for metadata
    fm_meta: dict[str, str] = {}
    fm = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n", text, re.DOTALL)
    body = text
    if fm:
        for ln in fm.group(1).splitlines():
            if ":" in ln:
                k, v = ln.split(":", 1)
                fm_meta[k.strip().lower()] = v.strip().strip("'\"")
        body = text[fm.end() :]

    if not title:
        title = fm_meta.get("title")
        if not title:
            hm = re.search(r"(?m)^#\s+(.+)$", body)
            title = hm.group(1).strip() if hm else path.stem
    if not year and fm_meta.get("year", "").isdigit():
        year = int(fm_meta["year"])
    if not edition and fm_meta.get("edition"):
        edition = fm_meta["edition"]
    if not domains and fm_meta.get("domain"):
        domains = [d.strip() for d in re.split(r"[,;]", fm_meta["domain"]) if d.strip()]

    # Support explicit page break markers (e.g. from MinerU/Docling Markdown exports)
    page_splits = re.split(r"(?im)^(?:<!--\s*page:\s*(\d+)\s*-->|---\s*page\s+(\d+)\s*---)\s*$", body)
    pages: list[PageRecord] = []
    if len(page_splits) > 1:
        # page_splits = [pre, g1, g2, text, g1, g2, text, ...]
        if page_splits[0].strip():
            pages.append(PageRecord(pdf_page=1, printed_page="1", text=page_splits[0], sha256=sha256_text(page_splits[0])))
        i = 1
        while i + 2 < len(page_splits):
            pno = int(page_splits[i] or page_splits[i + 1])
            ptxt = page_splits[i + 2]
            pages.append(PageRecord(pdf_page=pno, printed_page=_detect_printed_page(ptxt) or str(pno), text=ptxt, sha256=sha256_text(ptxt)))
            i += 3
    else:
        pages.append(PageRecord(pdf_page=1, printed_page="1", text=body, sha256=sha256_text(body)))

    objects, edges = _segment_paged_text(pages, doc_id=did, domains=domains or [])
    doc = DocumentRecord(
        doc_id=did,
        source_type="markdown",
        source_path=str(path.resolve()),
        sha256=sha256_bytes(raw_bytes),
        title=title or path.stem,
        authors=authors or [],
        year=year,
        edition=edition,
        domains=domains or [],
        page_count=len(pages),
        pages_parsed=len(pages),
        truncated=False,
        parser_used="markdown-native",
    )
    return doc, pages, objects, edges


def parse_mineru_json(
    path: Path,
    *,
    doc_id: str | None = None,
    title: str | None = None,
    authors: list[str] | None = None,
    year: int | None = None,
    edition: str | None = None,
    domains: list[str] | None = None,
) -> tuple[DocumentRecord, list[PageRecord], list[MathObjectRecord], list[EdgeRecord]]:
    """Ingest MinerU `*_content_list.json` preserving exact page_idx and equation blocks."""
    raw_bytes = path.read_bytes()
    items = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(items, list):
        raise ValueError("MinerU content_list JSON must be a list of blocks")
    did = make_doc_id(path, doc_id)

    by_page: dict[int, list[str]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        pno = int(item.get("page_idx", 0)) + 1
        btype = str(item.get("type", "text")).lower()
        txt = str(item.get("text") or item.get("latex") or "").strip()
        if not txt:
            continue
        if btype == "equation" and not (txt.startswith("$$") or txt.startswith("\\[")):
            txt = f"$${txt}$$"
        by_page.setdefault(pno, []).append(txt)

    pages = [
        PageRecord(
            pdf_page=pno,
            printed_page=_detect_printed_page("\n".join(lines)),
            text="\n".join(lines),
            sha256=sha256_text("\n".join(lines)),
        )
        for pno, lines in sorted(by_page.items())
    ]
    objects, edges = _segment_paged_text(pages, doc_id=did, domains=domains or [])
    doc = DocumentRecord(
        doc_id=did,
        source_type="mineru",
        source_path=str(path.resolve()),
        sha256=sha256_bytes(raw_bytes),
        title=title or path.stem,
        authors=authors or [],
        year=year,
        edition=edition,
        domains=domains or [],
        page_count=len(pages),
        pages_parsed=len(pages),
        truncated=False,
        parser_used="mineru-content-list",
    )
    return doc, pages, objects, edges


def parse_docling_json(
    path: Path,
    *,
    doc_id: str | None = None,
    title: str | None = None,
    authors: list[str] | None = None,
    year: int | None = None,
    edition: str | None = None,
    domains: list[str] | None = None,
) -> tuple[DocumentRecord, list[PageRecord], list[MathObjectRecord], list[EdgeRecord]]:
    """Ingest Docling JSON document export preserving page provenance and formula items."""
    raw_bytes = path.read_bytes()
    payload = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(payload, dict) or "texts" not in payload:
        raise ValueError("Docling JSON must be an object containing 'texts'")
    did = make_doc_id(path, doc_id)

    by_page: dict[int, list[str]] = {}
    for item in payload.get("texts", []):
        if not isinstance(item, dict):
            continue
        txt = str(item.get("text") or item.get("orig") or "").strip()
        if not txt:
            continue
        prov = item.get("prov") or []
        pno = int(prov[0].get("page_no", 1)) if prov and isinstance(prov[0], dict) else 1
        label = str(item.get("label", "")).lower()
        if label == "formula" and not (txt.startswith("$$") or txt.startswith("$")):
            txt = f"$${txt}$$"
        by_page.setdefault(pno, []).append(txt)

    pages = [
        PageRecord(
            pdf_page=pno,
            printed_page=_detect_printed_page("\n".join(lines)),
            text="\n".join(lines),
            sha256=sha256_text("\n".join(lines)),
        )
        for pno, lines in sorted(by_page.items())
    ]
    objects, edges = _segment_paged_text(pages, doc_id=did, domains=domains or [])
    doc = DocumentRecord(
        doc_id=did,
        source_type="docling",
        source_path=str(path.resolve()),
        sha256=sha256_bytes(raw_bytes),
        title=title or str(payload.get("name") or path.stem),
        authors=authors or [],
        year=year,
        edition=edition,
        domains=domains or [],
        page_count=len(pages),
        pages_parsed=len(pages),
        truncated=False,
        parser_used="docling-json",
    )
    return doc, pages, objects, edges


def _extract_pdf_pages_pymupdf(path: Path, max_pages: int | None) -> tuple[list[PageRecord], int, str]:
    import pymupdf  # type: ignore

    doc = pymupdf.open(str(path))
    try:
        total = len(doc)
        limit = total if max_pages is None else min(total, max_pages)
        pages: list[PageRecord] = []
        for idx in range(limit):
            txt = doc[idx].get_text("text") or ""
            pages.append(
                PageRecord(
                    pdf_page=idx + 1,
                    printed_page=_detect_printed_page(txt),
                    text=txt,
                    sha256=sha256_text(txt),
                )
            )
        return pages, total, "pymupdf"
    finally:
        doc.close()


def _extract_pdf_pages_pypdf(path: Path, max_pages: int | None) -> tuple[list[PageRecord], int, str]:
    from pypdf import PdfReader  # type: ignore

    reader = PdfReader(str(path))
    total = len(reader.pages)
    limit = total if max_pages is None else min(total, max_pages)
    pages: list[PageRecord] = []
    for idx in range(limit):
        txt = reader.pages[idx].extract_text() or ""
        pages.append(
            PageRecord(
                pdf_page=idx + 1,
                printed_page=_detect_printed_page(txt),
                text=txt,
                sha256=sha256_text(txt),
            )
        )
    return pages, total, "pypdf"


def _extract_pdf_pages_pdfplumber(path: Path, max_pages: int | None) -> tuple[list[PageRecord], int, str]:
    import pdfplumber  # type: ignore

    with pdfplumber.open(str(path)) as pdf:
        total = len(pdf.pages)
        limit = total if max_pages is None else min(total, max_pages)
        pages: list[PageRecord] = []
        for idx in range(limit):
            txt = pdf.pages[idx].extract_text() or ""
            pages.append(
                PageRecord(
                    pdf_page=idx + 1,
                    printed_page=_detect_printed_page(txt),
                    text=txt,
                    sha256=sha256_text(txt),
                )
            )
        return pages, total, "pdfplumber"


def parse_pdf_file(
    path: Path,
    *,
    doc_id: str | None = None,
    title: str | None = None,
    authors: list[str] | None = None,
    year: int | None = None,
    edition: str | None = None,
    domains: list[str] | None = None,
    parser: str = "auto",
    max_pages: int | None = None,
) -> tuple[DocumentRecord, list[PageRecord], list[MathObjectRecord], list[EdgeRecord]]:
    """Parse a PDF across ALL pages by default (never silently capped at 3 or 50 pages)."""
    if max_pages is not None and max_pages <= 0:
        raise ValueError("max_pages must be positive")
    if max_pages is not None and parser in ("mineru", "docling"):
        raise ValueError(f"{parser} does not support max_pages, use a full import or a native PDF adapter")
    raw_bytes = path.read_bytes()
    did = make_doc_id(path, doc_id)

    if parser == "mineru":
        exe = shutil.which("mineru") or shutil.which("magic-pdf")
        if not exe:
            raise RuntimeError("MinerU CLI ('mineru' or 'magic-pdf') is not installed. Install MinerU or pass pre-parsed *_content_list.json.")
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run([exe, "-p", str(path), "-o", tmp], capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                raise RuntimeError(f"MinerU failed (exit {proc.returncode}): {proc.stderr[:400]}")
            cl_files = sorted(Path(tmp).rglob("*_content_list.json"))
            if cl_files:
                doc, pages, objects, edges = parse_mineru_json(
                    cl_files[0], doc_id=did, title=title, authors=authors, year=year, edition=edition, domains=domains
                )
                doc.source_path = str(path.resolve())
                doc.sha256 = sha256_bytes(raw_bytes)
                doc.source_type = "pdf"
                doc.parser_used = "mineru-cli"
                return doc, pages, objects, edges
            raise RuntimeError("MinerU completed but produced no *_content_list.json")

    if parser == "docling":
        try:
            from docling.document_converter import DocumentConverter  # type: ignore
        except ImportError as exc:
            raise RuntimeError("Docling is not installed. Install 'docling' or pass a pre-exported Docling JSON/Markdown file.") from exc
        conv = DocumentConverter().convert(str(path))
        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "docling.json"
            out_json.write_text(json.dumps(conv.document.export_to_dict(), ensure_ascii=False), encoding="utf-8")
            doc, pages, objects, edges = parse_docling_json(
                out_json, doc_id=did, title=title, authors=authors, year=year, edition=edition, domains=domains
            )
            doc.source_path = str(path.resolve())
            doc.sha256 = sha256_bytes(raw_bytes)
            doc.source_type = "pdf"
            doc.parser_used = "docling-python"
            return doc, pages, objects, edges

    extractors: list[tuple[str, Any]] = []
    if parser == "pymupdf":
        extractors = [("pymupdf", _extract_pdf_pages_pymupdf)]
    elif parser == "pypdf":
        extractors = [("pypdf", _extract_pdf_pages_pypdf)]
    elif parser == "pdfplumber":
        extractors = [("pdfplumber", _extract_pdf_pages_pdfplumber)]
    else:
        extractors = [
            ("pymupdf", _extract_pdf_pages_pymupdf),
            ("pypdf", _extract_pdf_pages_pypdf),
            ("pdfplumber", _extract_pdf_pages_pdfplumber),
        ]

    pages: list[PageRecord] | None = None
    total_pages = 0
    parser_used = ""
    errors: list[str] = []
    for name, fn in extractors:
        try:
            pages, total_pages, parser_used = fn(path, max_pages)
            break
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    if pages is None:
        raise RuntimeError(f"No available PDF parser succeeded for {path}: {'; '.join(errors)}")

    objects, edges = _segment_paged_text(pages, doc_id=did, domains=domains or [])
    doc = DocumentRecord(
        doc_id=did,
        source_type="pdf",
        source_path=str(path.resolve()),
        sha256=sha256_bytes(raw_bytes),
        title=title or path.stem,
        authors=authors or [],
        year=year,
        edition=edition,
        domains=domains or [],
        page_count=total_pages,
        pages_parsed=len(pages),
        truncated=(len(pages) < total_pages),
        parser_used=parser_used,
    )
    return doc, pages, objects, edges


def parse_document(
    path: str | Path,
    *,
    doc_id: str | None = None,
    title: str | None = None,
    authors: list[str] | None = None,
    year: int | None = None,
    edition: str | None = None,
    domains: list[str] | None = None,
    parser: str = "auto",
    max_pages: int | None = None,
) -> tuple[DocumentRecord, list[PageRecord], list[MathObjectRecord], list[EdgeRecord]]:
    """Auto-dispatch parser by file extension / JSON format (LaTeX preferred when available)."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Source file not found: {p}")
    suf = p.suffix.lower()
    if suf in (".tex", ".ltx"):
        return parse_latex_file(p, doc_id=doc_id, title=title, authors=authors, year=year, edition=edition, domains=domains)
    if suf == ".pdf":
        return parse_pdf_file(
            p, doc_id=doc_id, title=title, authors=authors, year=year, edition=edition,
            domains=domains, parser=parser, max_pages=max_pages,
        )
    if suf in (".md", ".markdown", ".txt"):
        return parse_markdown_file(p, doc_id=doc_id, title=title, authors=authors, year=year, edition=edition, domains=domains)
    if suf == ".json":
        preview = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(preview, list):
            return parse_mineru_json(p, doc_id=doc_id, title=title, authors=authors, year=year, edition=edition, domains=domains)
        if isinstance(preview, dict) and "texts" in preview:
            return parse_docling_json(p, doc_id=doc_id, title=title, authors=authors, year=year, edition=edition, domains=domains)
        raise ValueError(f"Unsupported JSON format in {p}: expected MinerU list or Docling object with 'texts'")
    raise ValueError(f"Unsupported file extension '{suf}' for {p}")
