"""Versioned document storage, durable citations and source integrity checks."""

from __future__ import annotations

import json
import re
import sqlite3
from importlib import metadata
from pathlib import Path
from typing import Any

from . import schema
from .parsers import TEXT_HEADER_RE
from .schema import DocumentRecord, EdgeRecord, MathObjectRecord, PageRecord, sha256_bytes, sha256_text


def install(conn: sqlite3.Connection) -> None:
    """Add history without rewriting v1 object IDs, pages or verification records."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("SELECT value FROM kb_meta WHERE key='schema_version'").fetchone()
        if version and int(version[0]) == schema.SCHEMA_VERSION:
            return
        conn.execute("ALTER TABLE documents ADD COLUMN extraction_json TEXT")
        conn.execute("ALTER TABLE objects ADD COLUMN conditions_json TEXT")
        conn.execute("ALTER TABLE objects ADD COLUMN anchor_sha256 TEXT")
        conn.execute("""
            CREATE TABLE archived_documents (
                doc_id TEXT NOT NULL, revision INTEGER NOT NULL, document_json TEXT NOT NULL,
                PRIMARY KEY (doc_id, revision)
            )
        """)
        conn.execute("""
            CREATE TABLE archived_pages (
                doc_id TEXT NOT NULL, revision INTEGER NOT NULL, pdf_page INTEGER NOT NULL,
                printed_page TEXT, text TEXT NOT NULL, sha256 TEXT NOT NULL,
                PRIMARY KEY (doc_id, revision, pdf_page),
                FOREIGN KEY (doc_id, revision) REFERENCES archived_documents(doc_id, revision)
            )
        """)
        conn.execute("UPDATE kb_meta SET value=? WHERE key='schema_version'", (str(schema.SCHEMA_VERSION),))


def extraction_profile(doc: DocumentRecord, pages: list[PageRecord], parser: str, max_pages: int | None) -> str:
    backend = doc.parser_used.split("-")[0]
    try:
        version = metadata.version(backend) if doc.source_type == "pdf" else None
    except metadata.PackageNotFoundError:
        version = None
    profile = {
        "parser_version": schema.PARSER_VERSION, "adapter": doc.parser_used, "adapter_version": version,
        "requested_parser": parser, "max_pages": max_pages, "page_count": doc.page_count,
        "pages_parsed": len(pages), "truncated": doc.truncated, "path": doc.source_path,
        "title": doc.title, "authors": doc.authors, "year": doc.year, "edition": doc.edition, "domains": doc.domains,
        "page_manifest_sha256": sha256_text(json.dumps([(p.pdf_page, p.printed_page, p.sha256) for p in pages])),
    }
    return json.dumps(profile, sort_keys=True, ensure_ascii=False)


def cache_matches(
    conn: sqlite3.Connection, old: sqlite3.Row, doc: DocumentRecord, profile: str, pages: list[PageRecord],
) -> bool:
    """Do not report a fresh full import if any persisted page is missing or damaged."""
    if old["sha256"] != doc.sha256 or old["extraction_json"] != profile:
        return False
    if old["pages_parsed"] != len(pages) or old["page_count"] != doc.page_count or old["truncated"] != doc.truncated:
        return False
    stored = conn.execute(
        "SELECT pdf_page, printed_page, text, sha256 FROM pages WHERE doc_id=? ORDER BY pdf_page", (doc.doc_id,)
    )
    for expected in sorted(pages, key=lambda p: p.pdf_page):
        row = stored.fetchone()
        if not row or tuple(row) != (expected.pdf_page, expected.printed_page, expected.text, expected.sha256):
            return False
    return stored.fetchone() is None


def archive(conn: sqlite3.Connection, doc: sqlite3.Row) -> None:
    """Move the outgoing snapshot out of the live index in the caller's transaction.

    Objects and graph edges already have unique version-specific IDs and stay in place.
    The documents table holds the latest revision for each doc_id.
    """
    key = (doc["doc_id"], doc["revision"])
    conn.execute("INSERT INTO archived_documents VALUES (?, ?, ?)", (*key, json.dumps(dict(doc))))
    conn.execute("""
        INSERT INTO archived_pages(doc_id, revision, pdf_page, printed_page, text, sha256)
        SELECT doc_id, ?, pdf_page, printed_page, text, sha256 FROM pages WHERE doc_id=?
    """, (doc["revision"], doc["doc_id"]))
    conn.execute("DELETE FROM pages WHERE doc_id=?", (doc["doc_id"],))
    for table in ("objects_fts", "objects_trigram", "vectors"):
        conn.execute(
            f"DELETE FROM {table} WHERE object_id IN (SELECT id FROM objects WHERE doc_id=? AND revision=?)",
            key,
        )


def version_ids(objects: list[MathObjectRecord], edges: list[EdgeRecord], revision: int) -> None:
    """Revision 1 keeps its legacy IDs. '@' cannot occur in a document ID."""
    if revision <= 1:
        return
    names = {obj.id: f"{obj.id}@r{revision}" for obj in objects}
    for obj in objects:
        obj.id = names[obj.id]
        obj.dependencies = [names[k] for k in obj.dependencies]
        obj.proof_refs = [names[k] for k in obj.proof_refs]
        obj.counterexample_refs = [names[k] for k in obj.counterexample_refs]
    for edge in edges:
        edge.src_id = names[edge.src_id]
        edge.dst_id = names[edge.dst_id]


def reference(row: sqlite3.Row) -> str:
    return f"{row['doc_id']}@{row['revision']}/{row['id']}#{row['content_sha256']}"


def resolve(conn: sqlite3.Connection, value: str) -> sqlite3.Row:
    """A pinned reference can never fall back to the current edition or a bare ID."""
    oid = value.partition("/")[2].partition("#")[0] if "/" in value else value
    row = conn.execute("SELECT * FROM objects WHERE id=?", (oid,)).fetchone()
    if row is None:
        raise KeyError(f"Math object or revision not found: {value}")
    if "/" in value and (reference(row) != value or sha256_text(row["original_text"]) != row["content_sha256"]):
        raise ValueError(f"Document, revision, object or content hash mismatch: {value}")
    return row


def document(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    key = (row["doc_id"], row["revision"])
    active = conn.execute("SELECT * FROM documents WHERE doc_id=?", (key[0],)).fetchone()
    if active is None:
        raise KeyError(f"Missing document {key[0]}")
    if active["revision"] == key[1]:
        doc = dict(active)
    else:
        archived = conn.execute(
            "SELECT document_json FROM archived_documents WHERE doc_id=? AND revision=?", key
        ).fetchone()
        if archived is None:
            raise KeyError(f"Missing source revision {key[0]}@{key[1]}")
        doc = json.loads(archived[0])
    doc["current_revision"] = active["revision"]
    return doc


def source_pages(conn: sqlite3.Connection, row: sqlite3.Row, doc: dict[str, Any]) -> list[dict[str, Any]]:
    start = row["pdf_page"] or 1
    args = (row["doc_id"], start, row["pdf_page_end"] or start)
    if row["revision"] == doc["current_revision"]:
        table, suffix = "pages", ""
    else:
        table, suffix = "archived_pages", " AND revision=?"
        args = (*args, row["revision"])
    return [dict(r) for r in conn.execute(
        f"SELECT pdf_page, printed_page, text, sha256 FROM {table} "
        f"WHERE doc_id=? AND pdf_page BETWEEN ? AND ?{suffix} ORDER BY pdf_page", args
    )]


def anchor_digest(obj: MathObjectRecord | sqlite3.Row) -> str:
    fields = ("id", "obj_type", "title", "number", "label", "chapter", "pdf_page", "pdf_page_end",
              "printed_page", "line_start", "line_end", "original_text")
    values = vars(obj) if isinstance(obj, MathObjectRecord) else obj
    return sha256_text(json.dumps([values[k] for k in fields], ensure_ascii=False))


def matches_snapshot(row: sqlite3.Row, pages: list[dict[str, Any]]) -> bool:
    text = row["original_text"]
    if not text or not pages or sha256_text(text) != row["content_sha256"]:
        return False
    if "anchor_sha256" in row.keys() and row["anchor_sha256"] and anchor_digest(row) != row["anchor_sha256"]:
        return False
    if any(sha256_text(page["text"]) != page["sha256"] for page in pages):
        return False
    if row["pdf_page"] is None:
        lines = pages[0]["text"].splitlines(keepends=True)
        span = "".join(lines[row["line_start"] - 1:row["line_end"]])
        if row["obj_type"] == "section":
            return text in span
        # A correct prefix inside a longer theorem is insufficient, even if it was
        # given its own digest at ingest. Require both environment boundaries.
        start = span.find(text)
        while start >= 0:
            begin = re.search(r"\\begin\{([\w*]+)\}(?:\[[^\]]*\])?\s*$", span[:start])
            if begin and span[start + len(text):].lstrip().startswith(r"\end{" + begin[1] + "}"):
                return True
            start = span.find(text, start + len(text))
        return False
    if (pages[0]["pdf_page"], pages[-1]["pdf_page"]) != (row["pdf_page"], row["pdf_page_end"]):
        return False
    span = "\n\n".join(page["text"].replace("\r\n", "\n") for page in pages)
    if text.replace("\r\n", "\n") not in span:
        return False
    if row["obj_type"] == "section":
        return True
    header = TEXT_HEADER_RE.match(text)
    return bool(header and header.group("num") == row["number"])


def inspect_source(row: sqlite3.Row, doc: dict[str, Any], pages: list[dict[str, Any]],
                   disk_cache: dict[str, str | None]) -> dict[str, Any]:
    """Full-span integrity only. OCR fidelity and generated TeX numbering need human review."""
    match = matches_snapshot(row, pages)
    path = doc["source_path"]
    if path not in disk_cache:
        try:
            disk_cache[path] = sha256_bytes(Path(path).read_bytes())
        except OSError:
            disk_cache[path] = None
    current = disk_cache[path]
    file_status = "MISSING" if current is None else ("MATCH" if current == doc["sha256"] else "MODIFIED_STALE")
    if not match:
        status = "EXCERPT_MISMATCH"
    elif file_status == "MISSING":
        status = "SNAPSHOT_OK_SOURCE_FILE_MISSING"
    elif file_status == "MODIFIED_STALE":
        status = "SOURCE_MODIFIED_STALE"
    elif row["revision"] != doc["current_revision"]:
        status = "SUPERSEDED_REVISION"
    elif doc["truncated"]:
        status = "SNAPSHOT_OK_TRUNCATED"
    elif not doc.get("extraction_json"):
        status = "LEGACY_REINGEST_REQUIRED"
    else:
        status = "VERIFIED_EXACT"
    flags = json.loads(row["verification_json"])
    flags["source_checked_historically"] = bool(flags.get("source_checked"))
    flags["source_current"] = status == "VERIFIED_EXACT"
    flags["source_checked"] = flags["source_checked_historically"] and flags["source_current"]
    return {
        "status": status, "excerpt_in_stored_snapshot": match, "disk_file_status": file_status,
        "recorded_sha256": doc["sha256"], "current_sha256": current, "verification": flags,
        "number_check": "header" if row["pdf_page"] and row["number"] and row["obj_type"] != "section"
        else "manual",
    }
