"""SQLite-backed External Mathematical Knowledge Base & Theorem-Level Hybrid RAG Store.

Enforces strict separation from internal research memory (`memory.py` / `.aris/wiki/`):
- Validates `kb_meta.store_role == "external_math_rag"` before mutating any existing DB.
- Stores immutable verbatim page/file snapshots for source verification.
- Combines BM25 (FTS5 unicode61 + trigram), bilingual concept/token vector cosine,
  formula-structure matching, metadata/assumption filtering, and dependency-graph traversal.
- Never upgrades a retrieved literature hit to a proof (`proof_verdict` is always `None`).
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import revisions
from .assumptions import match_conditions
from .embeddings import (
    EmbedCallable,
    EmbedderSpec,
    SPARSE_EMBEDDER_NAME,
    resolve_embedder,
    vector_cosine,
)
from .parsers import parse_document
from .schema import (
    DocumentRecord,
    EdgeRecord,
    MathObjectRecord,
    PageRecord,
    SCHEMA_VERSION,
    STORE_ROLE,
    StoreSeparationError,
    compute_sparse_vector,
    cosine_similarity,
    expand_bilingual_terms,
    extract_formula_tokens,
    extract_quantifiers,
    normalize_statement,
    sha256_bytes,
    sha256_text,
)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _safe_fts_query(terms: list[str]) -> str:
    cleaned: list[str] = []
    seen: set[str] = set()
    for t in terms:
        tok = re.sub(r'["*():^~\\]', " ", t).strip()
        if not tok or len(tok) < 2:
            continue
        low = tok.lower()
        if low in seen:
            continue
        seen.add(low)
        cleaned.append(f'"{tok}"')
    return " OR ".join(cleaned[:24])


def _trigram_candidates(query: str) -> list[str]:
    """Return safe >=3-char substrings suitable for SQLite FTS5 trigram matching."""
    out: list[str] = []
    for seg in re.findall(r"[\u4e00-\u9fff]{3,}|[A-Za-z0-9_]{3,}", query or ""):
        if seg not in out:
            out.append(seg)
    return out[:12]


class KnowledgeStore:
    """External mathematical literature store (strictly isolated from internal research memory)."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        embed_fn: EmbedCallable | None = None,
        embedder_name: str | None = None,
        embed_url: str | None = None,
        embed_model: str | None = None,
        embed_api_key: str | None = None,
        embed_timeout: float = 15.0,
        read_only: bool = False,
    ) -> None:
        self.db_path = Path(db_path)
        self._embedder_cfg = {
            "embedder_name": embedder_name,
            "embed_url": embed_url,
            "embed_model": embed_model,
            "embed_api_key": embed_api_key,
            "embed_timeout": embed_timeout,
        }
        self._embed_fn: EmbedCallable | None = None
        self.embedder: EmbedderSpec = resolve_embedder(embed_fn, **self._embedder_cfg)
        self._embed_fn = embed_fn
        self.read_only = read_only
        self._conn = self._open_and_validate()

    @property
    def embed_fn(self) -> EmbedCallable | None:
        return self._embed_fn

    @embed_fn.setter
    def embed_fn(self, fn: EmbedCallable | None) -> None:
        self._embed_fn = fn
        self.embedder = resolve_embedder(fn, **self._embedder_cfg)

    def _open_and_validate(self) -> sqlite3.Connection:
        existed = self.db_path.exists() and self.db_path.stat().st_size > 0
        if not self.read_only:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if self.read_only:
            if not self.db_path.exists():
                raise FileNotFoundError(f"Knowledge DB does not exist: {self.db_path}")
            conn = sqlite3.connect(f"file:{self.db_path.as_posix()}?mode=ro", uri=True)
        else:
            conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")

        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if existed and tables:
            if "kb_meta" not in tables:
                conn.close()
                raise StoreSeparationError(
                    f"Refusing to open '{self.db_path}' as external math RAG store: "
                    f"existing tables {sorted(tables)[:8]} lack 'kb_meta' sentinel. "
                    "Keep external literature RAG strictly separate from internal research memory (memory.py / demo.sqlite)."
                )
            row = conn.execute("SELECT value FROM kb_meta WHERE key = 'store_role'").fetchone()
            role = row["value"] if row else None
            if role != STORE_ROLE:
                conn.close()
                raise StoreSeparationError(
                    f"Refusing to open '{self.db_path}': store_role={role!r}, expected {STORE_ROLE!r}."
                )
            version = conn.execute("SELECT value FROM kb_meta WHERE key='schema_version'").fetchone()
            if version is None or version[0] not in ("1", str(SCHEMA_VERSION)):
                conn.close()
                raise StoreSeparationError("Unsupported external math RAG schema version.")
            if not self.read_only and version[0] == "1":
                revisions.install(conn)
        elif not self.read_only:
            self._init_schema(conn)
        return conn

    def _init_schema(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS kb_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS documents (
                doc_id TEXT PRIMARY KEY,
                source_type TEXT NOT NULL,
                source_path TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                title TEXT NOT NULL,
                authors_json TEXT NOT NULL,
                year INTEGER,
                edition TEXT,
                domains_json TEXT NOT NULL,
                page_count INTEGER NOT NULL,
                pages_parsed INTEGER NOT NULL,
                truncated INTEGER NOT NULL DEFAULT 0,
                parser_used TEXT NOT NULL,
                ingested_at TEXT NOT NULL,
                revision INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS pages (
                doc_id TEXT NOT NULL,
                pdf_page INTEGER NOT NULL,
                printed_page TEXT,
                text TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                PRIMARY KEY (doc_id, pdf_page),
                FOREIGN KEY (doc_id) REFERENCES documents(doc_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS objects (
                id TEXT PRIMARY KEY,
                doc_id TEXT NOT NULL,
                obj_type TEXT NOT NULL,
                title TEXT NOT NULL,
                number TEXT,
                label TEXT,
                chapter TEXT,
                domains_json TEXT NOT NULL,
                pdf_page INTEGER,
                pdf_page_end INTEGER,
                printed_page TEXT,
                line_start INTEGER,
                line_end INTEGER,
                original_text TEXT NOT NULL,
                latex_text TEXT NOT NULL,
                normalized_text TEXT NOT NULL,
                assumptions_json TEXT NOT NULL,
                predicates_json TEXT NOT NULL,
                conclusions_json TEXT NOT NULL,
                quantifiers_json TEXT NOT NULL,
                formula_tokens_json TEXT NOT NULL,
                dependencies_json TEXT NOT NULL,
                proof_refs_json TEXT NOT NULL,
                counterexample_refs_json TEXT NOT NULL,
                verification_json TEXT NOT NULL,
                content_sha256 TEXT NOT NULL,
                revision INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (doc_id) REFERENCES documents(doc_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_objects_doc ON objects(doc_id);
            CREATE INDEX IF NOT EXISTS idx_objects_type ON objects(obj_type);
            CREATE INDEX IF NOT EXISTS idx_objects_label ON objects(label);

            CREATE TABLE IF NOT EXISTS edges (
                src_id TEXT NOT NULL,
                dst_id TEXT NOT NULL,
                edge_type TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (src_id, dst_id, edge_type),
                FOREIGN KEY (src_id) REFERENCES objects(id) ON DELETE CASCADE,
                FOREIGN KEY (dst_id) REFERENCES objects(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst_id);

            CREATE TABLE IF NOT EXISTS vectors (
                object_id TEXT PRIMARY KEY,
                vector_json TEXT NOT NULL,
                embedder TEXT NOT NULL,
                FOREIGN KEY (object_id) REFERENCES objects(id) ON DELETE CASCADE
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS objects_fts USING fts5(
                object_id UNINDEXED,
                title,
                number,
                label,
                domains,
                normalized_text,
                assumptions,
                conclusions,
                formula_tokens,
                bilingual_terms,
                tokenize = 'unicode61'
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS objects_trigram USING fts5(
                object_id UNINDEXED,
                title,
                original_text,
                normalized_text,
                tokenize = 'trigram'
            );
            """
        )
        conn.execute(
            "INSERT OR REPLACE INTO kb_meta(key, value) VALUES ('store_role', ?), ('schema_version', ?), ('created_at', ?)",
            (STORE_ROLE, "1", utc_now()),
        )
        conn.commit()
        revisions.install(conn)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "KnowledgeStore":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def _compute_vec(self, text: str, formula_tokens: list[str]) -> tuple[dict[str, float] | list[float], str]:
        return self.embedder.embed(text, formula_tokens)

    def reindex_vectors(self) -> dict[str, Any]:
        """Recompute stored vectors for all active objects using the configured embedder."""
        if self.read_only:
            raise PermissionError("KnowledgeStore opened read_only=True")
        rows = self._conn.execute(
            "SELECT o.id, o.title, o.normalized_text, o.predicates_json, o.formula_tokens_json "
            "FROM objects o JOIN documents d ON d.doc_id=o.doc_id AND d.revision=o.revision"
        ).fetchall()
        updated = 0
        with self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            for row in rows:
                preds = json.loads(row["predicates_json"])
                ftoks = json.loads(row["formula_tokens_json"])
                bilingual = expand_bilingual_terms(f"{row['title']} {row['normalized_text']} {' '.join(preds)}")
                vec_text = f"{row['title']} {row['normalized_text']} {' '.join(preds)} {' '.join(bilingual)}"
                vec, embedder_name = self._compute_vec(vec_text, ftoks)
                self._conn.execute(
                    "INSERT OR REPLACE INTO vectors(object_id, vector_json, embedder) VALUES (?, ?, ?)",
                    (row["id"], json.dumps(vec, separators=(",", ":")), embedder_name),
                )
                updated += 1
        return {
            "status": "reindexed",
            "embedder": self.embedder.name,
            "is_dense": self.embedder.is_dense,
            "objects_reindexed": updated,
        }

    def ingest(
        self,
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
        update: bool = False,
    ) -> dict[str, Any]:
        """Ingest an external mathematical document (LaTeX, PDF, Markdown, MinerU, Docling)."""
        if self.read_only:
            raise PermissionError("KnowledgeStore opened read_only=True")

        doc, pages, objects, edges = parse_document(
            path,
            doc_id=doc_id,
            title=title,
            authors=authors,
            year=year,
            edition=edition,
            domains=domains,
            parser=parser,
            max_pages=max_pages,
        )

        profile = revisions.extraction_profile(doc, pages, parser, max_pages)
        with self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            existing = self._conn.execute("SELECT * FROM documents WHERE doc_id=?", (doc.doc_id,)).fetchone()
            if existing is not None:
                if existing["sha256"] != doc.sha256 and not update:
                    raise ValueError(
                        f"Document '{doc.doc_id}' already exists with different content (sha256={existing['sha256'][:12]}). "
                        "Pass update=True to ingest a new revision."
                    )
                if not update and revisions.cache_matches(self._conn, existing, doc, profile, pages):
                    return self._ingest_result(doc.doc_id, "unchanged")
                doc.revision = int(existing["revision"]) + 1
                revisions.archive(self._conn, existing)
                revisions.version_ids(objects, edges, doc.revision)
            self._insert_parsed(doc, pages, objects, edges, profile)
            return self._ingest_result(doc.doc_id, "updated" if existing else "ingested")

    def _ingest_result(self, doc_id: str, status: str) -> dict[str, Any]:
        doc = self._conn.execute("SELECT * FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
        key = (doc_id, doc["revision"])
        counts = dict(self._conn.execute(
            "SELECT obj_type, COUNT(*) FROM objects WHERE doc_id=? AND revision=? GROUP BY obj_type", key
        ))
        edge_count = self._conn.execute(
            "SELECT COUNT(*) FROM edges e JOIN objects o ON e.src_id=o.id WHERE o.doc_id=? AND o.revision=?", key
        ).fetchone()[0]
        return {
            "status": status, "doc_id": doc_id, "revision": doc["revision"], "sha256": doc["sha256"],
            "source_type": doc["source_type"], "parser_used": doc["parser_used"],
            "extraction": json.loads(doc["extraction_json"]),
            "page_count": doc["page_count"], "pages_parsed": doc["pages_parsed"],
            "truncated": bool(doc["truncated"]), "objects_count": sum(counts.values()),
            "edges_count": edge_count, "object_type_counts": counts,
        }

    def _insert_parsed(
        self,
        doc: DocumentRecord,
        pages: list[PageRecord],
        objects: list[MathObjectRecord],
        edges: list[EdgeRecord],
        profile: str,
    ) -> None:
        now = utc_now()
        self._conn.execute(
            """
            INSERT INTO documents(
                doc_id, source_type, source_path, sha256, title, authors_json, year, edition,
                domains_json, page_count, pages_parsed, truncated, parser_used, ingested_at, revision, extraction_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(doc_id) DO UPDATE SET
                source_type=excluded.source_type, source_path=excluded.source_path, sha256=excluded.sha256,
                title=excluded.title, authors_json=excluded.authors_json, year=excluded.year, edition=excluded.edition,
                domains_json=excluded.domains_json, page_count=excluded.page_count, pages_parsed=excluded.pages_parsed,
                truncated=excluded.truncated, parser_used=excluded.parser_used, ingested_at=excluded.ingested_at,
                revision=excluded.revision, extraction_json=excluded.extraction_json
            """,
            (
                doc.doc_id,
                doc.source_type,
                doc.source_path,
                doc.sha256,
                doc.title,
                json.dumps(doc.authors, ensure_ascii=False),
                doc.year,
                doc.edition,
                json.dumps(doc.domains, ensure_ascii=False),
                doc.page_count,
                doc.pages_parsed,
                1 if doc.truncated else 0,
                doc.parser_used,
                now,
                doc.revision,
                profile,
            ),
        )
        for p in pages:
            self._conn.execute(
                "INSERT INTO pages(doc_id, pdf_page, printed_page, text, sha256) VALUES (?, ?, ?, ?, ?)",
                (doc.doc_id, p.pdf_page, p.printed_page, p.text, p.sha256),
            )
        for obj in objects:
            bilingual = expand_bilingual_terms(f"{obj.title} {obj.normalized_text} {' '.join(obj.predicates)}")
            content_sha = sha256_text(obj.original_text)
            self._conn.execute(
                """
                INSERT INTO objects(
                    id, doc_id, obj_type, title, number, label, chapter, domains_json,
                    pdf_page, pdf_page_end, printed_page, line_start, line_end,
                    original_text, latex_text, normalized_text,
                    assumptions_json, predicates_json, conclusions_json,
                    quantifiers_json, formula_tokens_json,
                    dependencies_json, proof_refs_json, counterexample_refs_json,
                    verification_json, content_sha256, revision, conditions_json, anchor_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    obj.id,
                    obj.doc_id,
                    obj.obj_type,
                    obj.title,
                    obj.number,
                    obj.label,
                    obj.chapter,
                    json.dumps(obj.domains, ensure_ascii=False),
                    obj.pdf_page,
                    obj.pdf_page_end,
                    obj.printed_page,
                    obj.line_start,
                    obj.line_end,
                    obj.original_text,
                    obj.latex_text,
                    obj.normalized_text,
                    json.dumps(obj.assumptions, ensure_ascii=False),
                    json.dumps(obj.predicates, ensure_ascii=False),
                    json.dumps(obj.conclusions, ensure_ascii=False),
                    json.dumps(obj.quantifiers, ensure_ascii=False),
                    json.dumps(obj.formula_tokens, ensure_ascii=False),
                    json.dumps(obj.dependencies, ensure_ascii=False),
                    json.dumps(obj.proof_refs, ensure_ascii=False),
                    json.dumps(obj.counterexample_refs, ensure_ascii=False),
                    json.dumps(obj.verification, ensure_ascii=False),
                    content_sha,
                    doc.revision,
                    json.dumps(obj.conditions, ensure_ascii=False),
                    revisions.anchor_digest(obj),
                ),
            )
            vec_text = f"{obj.title} {obj.normalized_text} {' '.join(obj.predicates)} {' '.join(bilingual)}"
            vec, embedder = self._compute_vec(vec_text, obj.formula_tokens)
            self._conn.execute(
                "INSERT INTO vectors(object_id, vector_json, embedder) VALUES (?, ?, ?)",
                (obj.id, json.dumps(vec, separators=(",", ":")), embedder),
            )
            self._conn.execute(
                """
                INSERT INTO objects_fts(
                    object_id, title, number, label, domains, normalized_text,
                    assumptions, conclusions, formula_tokens, bilingual_terms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    obj.id,
                    obj.title,
                    obj.number or "",
                    obj.label or "",
                    " ".join(obj.domains),
                    obj.normalized_text,
                    " ".join(obj.assumptions) + " " + " ".join(obj.predicates),
                    " ".join(obj.conclusions),
                    " ".join(obj.formula_tokens),
                    " ".join(bilingual),
                ),
            )
            self._conn.execute(
                """
                INSERT INTO objects_trigram(object_id, title, original_text, normalized_text)
                VALUES (?, ?, ?, ?)
                """,
                (obj.id, obj.title, obj.original_text, obj.normalized_text),
            )

        valid_ids = {o.id for o in objects}
        for e in edges:
            if e.src_id in valid_ids and e.dst_id in valid_ids:
                self._conn.execute(
                    "INSERT OR IGNORE INTO edges(src_id, dst_id, edge_type, note) VALUES (?, ?, ?, ?)",
                    (e.src_id, e.dst_id, e.edge_type, e.note),
                )

    def _row_to_object_dict(
        self, row: sqlite3.Row, *, include_source_page: bool = False, disk_cache: dict[str, str | None] | None = None,
    ) -> dict[str, Any]:
        doc_row = revisions.document(self._conn, row)
        pages = revisions.source_pages(self._conn, row, doc_row)
        check = revisions.inspect_source(row, doc_row, pages, disk_cache if disk_cache is not None else {})
        return {
            **({"source_pages": pages} if include_source_page else {}),
            "reference": revisions.reference(row),
            "conditions": json.loads(row["conditions_json"]) if doc_row.get("extraction_json") else [],
            "source_status": check["status"],
            "id": row["id"],
            "type": row["obj_type"],
            "title": row["title"],
            "domain": json.loads(row["domains_json"]),
            "source": {
                "document_id": row["doc_id"],
                "document_title": doc_row["title"] if doc_row else None,
                "source_type": doc_row["source_type"] if doc_row else None,
                "source_path": doc_row["source_path"] if doc_row else None,
                "edition": doc_row["edition"] if doc_row else None,
                "year": doc_row["year"] if doc_row else None,
                "chapter": row["chapter"],
                "theorem_number": row["number"],
                "label": row["label"],
                "pdf_page": row["pdf_page"],
                "pdf_page_end": row["pdf_page_end"],
                "printed_page": row["printed_page"],
                "line_start": row["line_start"],
                "line_end": row["line_end"],
                "revision": row["revision"],
                "current_revision": doc_row["current_revision"],
                "sha256": doc_row["sha256"],
                "parser_used": doc_row["parser_used"],
                "truncated_document": bool(doc_row["truncated"]),
                "number_check": check["number_check"],
            },
            "statement": {
                "original": row["original_text"],
                "latex": row["latex_text"],
                "normalized": row["normalized_text"],
            },
            "assumptions": json.loads(row["assumptions_json"]),
            "predicates": json.loads(row["predicates_json"]),
            "conclusion": json.loads(row["conclusions_json"]),
            "quantifiers": json.loads(row["quantifiers_json"]),
            "formula_tokens": json.loads(row["formula_tokens_json"]),
            "dependencies": json.loads(row["dependencies_json"]),
            "proof_refs": json.loads(row["proof_refs_json"]),
            "counterexample_refs": json.loads(row["counterexample_refs_json"]),
            "verification": check["verification"],
            "content_sha256": row["content_sha256"],
            "store_role": STORE_ROLE,
            "proof_verdict": None,
        }

    def get(
        self, object_id: str, *, include_source_page: bool = False,
        revision: int | None = None, content_sha256: str | None = None,
    ) -> dict[str, Any]:
        """Accept either a version-specific object ID or a complete pinned reference."""
        row = revisions.resolve(self._conn, object_id)
        if revision is not None and revision != row["revision"]:
            raise KeyError(f"Object {object_id} does not belong to revision {revision}")
        if content_sha256 is not None and (
            content_sha256 != row["content_sha256"] or sha256_text(row["original_text"]) != content_sha256
        ):
            raise ValueError(f"Content hash mismatch for {object_id}")
        return self._row_to_object_dict(row, include_source_page=include_source_page)

    def graph(self, object_id: str, *, depth: int = 1, direction: str = "both") -> dict[str, Any]:
        """Return upstream dependencies, downstream dependents, proofs, remarks, and counterexamples."""
        object_id = revisions.resolve(self._conn, object_id)["id"]

        visited: set[str] = {object_id}
        frontier: set[str] = {object_id}
        edges_found: list[dict[str, Any]] = []
        seen_edges: set[tuple[str, str, str]] = set()

        for _ in range(max(1, min(depth, 4))):
            next_frontier: set[str] = set()
            for cur in sorted(frontier):
                if direction in ("out", "both"):
                    for r in self._conn.execute(
                        "SELECT src_id, dst_id, edge_type, note FROM edges WHERE src_id = ?", (cur,)
                    ).fetchall():
                        key = (r["src_id"], r["dst_id"], r["edge_type"])
                        if key not in seen_edges:
                            seen_edges.add(key)
                            edges_found.append(dict(r))
                        if r["dst_id"] not in visited:
                            visited.add(r["dst_id"])
                            next_frontier.add(r["dst_id"])
                if direction in ("in", "both"):
                    for r in self._conn.execute(
                        "SELECT src_id, dst_id, edge_type, note FROM edges WHERE dst_id = ?", (cur,)
                    ).fetchall():
                        key = (r["src_id"], r["dst_id"], r["edge_type"])
                        if key not in seen_edges:
                            seen_edges.add(key)
                            edges_found.append(dict(r))
                        if r["src_id"] not in visited:
                            visited.add(r["src_id"])
                            next_frontier.add(r["src_id"])
            frontier = next_frontier
            if not frontier:
                break

        nodes: list[dict[str, Any]] = []
        for oid in sorted(visited):
            row = self._conn.execute("SELECT * FROM objects WHERE id = ?", (oid,)).fetchone()
            if row is not None:
                nodes.append(
                    {
                        "id": row["id"],
                        "reference": revisions.reference(row),
                        "type": row["obj_type"],
                        "title": row["title"],
                        "theorem_number": row["number"],
                        "pdf_page": row["pdf_page"],
                        "predicates": json.loads(row["predicates_json"]),
                        "quantifiers": json.loads(row["quantifiers_json"]),
                        "excerpt": row["normalized_text"][:240],
                    }
                )
        return {
            "root_id": object_id,
            "depth": depth,
            "direction": direction,
            "nodes": nodes,
            "edges": edges_found,
        }

    def _build_metadata_prefilter(
        self,
        obj_types: list[str] | None,
        want_domains: set[str],
        req_preds: set[str],
    ) -> tuple[list[str], list[Any]]:
        where_clauses: list[str] = []
        params: list[Any] = []
        if obj_types:
            placeholders = ",".join("?" for _ in obj_types)
            where_clauses.append(f"o.obj_type IN ({placeholders})")
            params.extend([t.lower() for t in obj_types])
        if want_domains:
            dom_clauses = ["lower(o.domains_json) LIKE ?" for _ in want_domains]
            where_clauses.append("(" + " OR ".join(dom_clauses) + ")")
            params.extend([f'%"{d}"%' for d in sorted(want_domains)])
        for pred in sorted(req_preds):
            where_clauses.append("lower(o.predicates_json) LIKE ?")
            params.append(f'%"{pred}"%')
        return where_clauses, params

    def _fetch_candidate_rows(
        self,
        candidate_ids: list[str],
        where_clauses: list[str],
        params: list[Any],
    ) -> list[sqlite3.Row]:
        if not candidate_ids:
            return []
        rows: list[sqlite3.Row] = []
        chunk_size = 800
        for i in range(0, len(candidate_ids), chunk_size):
            chunk = candidate_ids[i : i + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            clauses = [f"o.id IN ({placeholders})", *where_clauses]
            sql = (
                "SELECT o.*, v.vector_json, v.embedder FROM objects o "
                "JOIN documents d ON d.doc_id=o.doc_id AND d.revision=o.revision "
                "LEFT JOIN vectors v ON v.object_id=o.id "
                "WHERE " + " AND ".join(clauses)
            )
            rows.extend(self._conn.execute(sql, [*chunk, *params]).fetchall())
        return rows

    def search(
        self,
        query: str,
        *,
        obj_types: list[str] | None = None,
        domains: list[str] | None = None,
        required_assumptions: list[str] | None = None,
        exclude_assumptions: list[str] | None = None,
        formula: str | None = None,
        limit: int = 10,
        include_graph: bool = False,
        candidate_k: int = 300,
    ) -> dict[str, Any]:
        """Two-stage hybrid retrieval: indexed Top-K candidate pre-filter -> vector/formula rerank.

        Stage 1 collects up to `candidate_k` candidate IDs via SQLite FTS5 (BM25 + formula tokens),
        FTS5 trigram, exact ID/label/title lookup, and SQL metadata pre-filters, avoiding full-table
        `vector_json` deserialization on large corpora (`10^4+` theorems). Pass `candidate_k=0` to
        force an exhaustive scan.
        """
        q_norm = normalize_statement(query)
        bilingual_exp = expand_bilingual_terms(q_norm)
        query_formula_tokens = extract_formula_tokens(formula or query)
        q_vec_text = f"{q_norm} {' '.join(bilingual_exp)}".strip()
        q_vec, q_embedder = self._compute_vec(q_vec_text, query_formula_tokens)
        q_is_dense = isinstance(q_vec, list)
        q_sparse_fallback: dict[str, float] | None = None

        req_preds = {p.lower().strip() for p in (required_assumptions or []) if p.strip()}
        exc_preds = {p.lower().strip() for p in (exclude_assumptions or []) if p.strip()}
        want_domains = {d.lower().strip() for d in (domains or []) if d.strip()}
        q_low = q_norm.lower()
        effective_k = max(int(candidate_k), max(1, limit) * 5) if candidate_k > 0 else 0

        # 1. BM25 score map (FTS5 unicode61: text + bilingual terms + formula tokens)
        bm25_scores: dict[str, float] = {}
        fts_limit = effective_k if effective_k > 0 else 1000
        fts_terms = re.findall(r"[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]+", q_norm) + bilingual_exp
        fts_expr = _safe_fts_query(fts_terms)
        if fts_expr:
            try:
                for row in self._conn.execute(
                    "SELECT object_id, bm25(objects_fts) AS rank FROM objects_fts WHERE objects_fts MATCH ? ORDER BY rank LIMIT ?",
                    (fts_expr, fts_limit),
                ).fetchall():
                    # SQLite bm25() returns negative numbers (more negative = better)
                    raw_bm25 = max(0.0, -float(row["rank"]))
                    bm25_scores[row["object_id"]] = raw_bm25 / (raw_bm25 + 4.0)
            except sqlite3.OperationalError:
                pass

        # 1b. Formula-token FTS5 recall (captures pure or heavy formula queries without full scan)
        formula_fts_ids: list[str] = []
        if query_formula_tokens:
            formula_expr = _safe_fts_query(query_formula_tokens)
            if formula_expr:
                try:
                    for row in self._conn.execute(
                        "SELECT object_id FROM objects_fts WHERE formula_tokens MATCH ? ORDER BY bm25(objects_fts) LIMIT ?",
                        (formula_expr, min(fts_limit, 200)),
                    ).fetchall():
                        formula_fts_ids.append(row["object_id"])
                except sqlite3.OperationalError:
                    pass

        # 2. Trigram boost for CJK / exact substring queries
        trigram_scores: dict[str, float] = {}
        trigram_limit = min(max(40, effective_k // 2 if effective_k > 0 else 80), 120)
        for seg in _trigram_candidates(q_norm):
            try:
                for row in self._conn.execute(
                    'SELECT object_id FROM objects_trigram WHERE objects_trigram MATCH ? LIMIT ?',
                    (f'"{seg}"', trigram_limit),
                ).fetchall():
                    trigram_scores[row["object_id"]] = max(trigram_scores.get(row["object_id"], 0.0), 0.75)
            except sqlite3.OperationalError:
                pass

        # 3. Stage-1 candidate selection (avoiding full-table vector_json scan on large KBs)
        where_clauses, params = self._build_metadata_prefilter(obj_types, want_domains, req_preds)
        total_active = int(
            self._conn.execute(
                "SELECT COUNT(*) FROM objects o JOIN documents d ON d.doc_id=o.doc_id AND d.revision=o.revision"
            ).fetchone()[0]
        )

        candidate_rows: list[sqlite3.Row]
        if effective_k == 0 or total_active <= effective_k:
            funnel_mode = "exhaustive" if effective_k == 0 else "small_corpus_full"
            sql = (
                "SELECT o.*, v.vector_json, v.embedder FROM objects o "
                "JOIN documents d ON d.doc_id=o.doc_id AND d.revision=o.revision "
                "LEFT JOIN vectors v ON v.object_id=o.id"
            )
            if where_clauses:
                sql += " WHERE " + " AND ".join(where_clauses)
            candidate_rows = self._conn.execute(sql, params).fetchall()
        elif not q_norm and not formula:
            funnel_mode = "metadata_scan"
            sql = (
                "SELECT o.*, v.vector_json, v.embedder FROM objects o "
                "JOIN documents d ON d.doc_id=o.doc_id AND d.revision=o.revision "
                "LEFT JOIN vectors v ON v.object_id=o.id"
            )
            if where_clauses:
                sql += " WHERE " + " AND ".join(where_clauses)
            sql += " LIMIT ?"
            candidate_rows = self._conn.execute(sql, [*params, effective_k]).fetchall()
        else:
            funnel_mode = "prefilter_top_k"
            candidate_ids: list[str] = []
            seen_ids: set[str] = set()

            def _add_candidate(oid: str) -> bool:
                if oid not in seen_ids:
                    if len(candidate_ids) >= effective_k:
                        return False
                    seen_ids.add(oid)
                    candidate_ids.append(oid)
                return True

            # 3a. Exact ID / label / title lookup (indexed & cheap, no vector blob read)
            if q_low:
                exact_where = list(where_clauses)
                exact_params = list(params)
                if len(q_low) >= 2:
                    exact_where.append("(lower(o.id) = ? OR lower(COALESCE(o.label, '')) = ? OR lower(o.title) LIKE ?)")
                    exact_params.extend([q_low, q_low, f"%{q_low}%"])
                else:
                    exact_where.append("(lower(o.id) = ? OR lower(COALESCE(o.label, '')) = ?)")
                    exact_params.extend([q_low, q_low])
                exact_sql = (
                    "SELECT o.id FROM objects o "
                    "JOIN documents d ON d.doc_id=o.doc_id AND d.revision=o.revision "
                    "WHERE " + " AND ".join(exact_where) + " LIMIT 50"
                )
                for row in self._conn.execute(exact_sql, exact_params).fetchall():
                    if not _add_candidate(row["id"]):
                        break

            # 3b. Merge FTS5 BM25, trigram, and formula-token recalls (highest lexical priority first)
            lexical_ranked = sorted(
                set(bm25_scores) | set(trigram_scores),
                key=lambda oid: (-(max(bm25_scores.get(oid, 0.0), trigram_scores.get(oid, 0.0))), oid),
            )
            for oid in lexical_ranked:
                if not _add_candidate(oid):
                    break
            for oid in formula_fts_ids:
                if not _add_candidate(oid):
                    break

            # 3c. Short CJK (1-2 char) recall not indexed by trigram
            if len(candidate_ids) < effective_k and q_norm:
                short_cjk = [seg for seg in re.findall(r"[\u4e00-\u9fff]{1,2}", q_norm) if seg]
                if short_cjk:
                    cjk_where = list(where_clauses)
                    cjk_params = list(params)
                    cjk_where.append("(" + " OR ".join("o.normalized_text LIKE ?" for _ in short_cjk[:6]) + ")")
                    cjk_params.extend([f"%{seg}%" for seg in short_cjk[:6]])
                    cjk_sql = (
                        "SELECT o.id FROM objects o "
                        "JOIN documents d ON d.doc_id=o.doc_id AND d.revision=o.revision "
                        "WHERE " + " AND ".join(cjk_where) + " LIMIT ?"
                    )
                    remaining = effective_k - len(candidate_ids)
                    for row in self._conn.execute(cjk_sql, [*cjk_params, remaining]).fetchall():
                        if not _add_candidate(row["id"]):
                            break

            # 3d. Filtered or dense-embedder backfill when strict filters/synonyms narrow lexical hits
            min_backfill_target = min(effective_k, max(limit * 4, 40))
            if where_clauses and len(candidate_ids) < min_backfill_target:
                bf_sql = (
                    "SELECT o.id FROM objects o "
                    "JOIN documents d ON d.doc_id=o.doc_id AND d.revision=o.revision "
                    "WHERE " + " AND ".join(where_clauses) + " LIMIT ?"
                )
                for row in self._conn.execute(bf_sql, [*params, min_backfill_target]).fetchall():
                    if not _add_candidate(row["id"]):
                        break
            elif q_is_dense and len(candidate_ids) < max(limit, 10):
                funnel_mode = "prefilter_dense_backfill"
                bf_where = ["v.embedder = ?", *where_clauses]
                bf_sql = (
                    "SELECT o.id FROM objects o "
                    "JOIN documents d ON d.doc_id=o.doc_id AND d.revision=o.revision "
                    "JOIN vectors v ON v.object_id=o.id "
                    "WHERE " + " AND ".join(bf_where) + " LIMIT ?"
                )
                for row in self._conn.execute(bf_sql, [q_embedder, *params, effective_k]).fetchall():
                    if not _add_candidate(row["id"]):
                        break

            candidate_rows = self._fetch_candidate_rows(candidate_ids, where_clauses, params)

        # 4. Stage-2 reranking (exact assumption filters + vector & formula scoring only on shortlist)
        scored: list[tuple[float, dict[str, Any], sqlite3.Row]] = []
        embedder_mismatch_count = 0
        q_ftoks = set(query_formula_tokens)
        for row in candidate_rows:
            row_domains = {d.lower() for d in json.loads(row["domains_json"])}
            if want_domains and not (want_domains & row_domains):
                continue
            row_preds = {p.lower() for p in json.loads(row["predicates_json"])}
            if req_preds and not req_preds.issubset(row_preds):
                continue
            if exc_preds and (exc_preds & row_preds):
                continue

            oid = row["id"]
            b_score = bm25_scores.get(oid, 0.0)
            t_score = trigram_scores.get(oid, 0.0)
            vec = json.loads(row["vector_json"]) if row["vector_json"] else ({} if not q_is_dense else [])
            row_embedder = row["embedder"] if "embedder" in row.keys() else SPARSE_EMBEDDER_NAME

            v_score_raw: float | None
            if row_embedder == q_embedder or (not q_is_dense and isinstance(vec, dict)):
                v_score_raw = vector_cosine(q_vec, vec)
            else:
                v_score_raw = None

            if v_score_raw is None:
                embedder_mismatch_count += 1
                if q_sparse_fallback is None:
                    q_sparse_fallback = compute_sparse_vector(q_vec_text, formula_tokens=query_formula_tokens)
                if isinstance(vec, dict):
                    v_score = cosine_similarity(q_sparse_fallback, vec)
                else:
                    row_bilingual = expand_bilingual_terms(f"{row['title']} {row['normalized_text']}")
                    row_sparse = compute_sparse_vector(
                        f"{row['title']} {row['normalized_text']} {' '.join(row_bilingual)}",
                        formula_tokens=json.loads(row["formula_tokens_json"]),
                    )
                    v_score = cosine_similarity(q_sparse_fallback, row_sparse)
            else:
                v_score = v_score_raw

            # Formula structure Jaccard/overlap score
            row_ftoks = set(json.loads(row["formula_tokens_json"]))
            if q_ftoks and row_ftoks:
                f_score = len(q_ftoks & row_ftoks) / max(1, len(q_ftoks))
            else:
                f_score = 0.0

            # Exact ID / label / theorem-number / title match bonus
            exact_bonus = 0.0
            if q_low and (
                q_low == oid.lower()
                or (row["label"] and q_low == row["label"].lower())
                or (row["title"] and q_low in row["title"].lower())
                or (row["number"] and f"{row['obj_type']} {row['number']}".lower() in q_low)
            ):
                exact_bonus = 0.35

            # Prefer core mathematical claims slightly over remarks/sections when scores tie
            type_weight = 1.0 if row["obj_type"] in ("theorem", "lemma", "proposition", "corollary", "definition", "assumption", "counterexample") else 0.85

            if formula:
                combined = (0.20 * max(b_score, t_score) + 0.30 * v_score + 0.50 * f_score + exact_bonus) * type_weight
            else:
                combined = (0.35 * max(b_score, t_score) + 0.45 * v_score + 0.20 * f_score + exact_bonus) * type_weight

            if combined <= 0.01 and q_norm:
                continue

            breakdown = {
                "combined": round(combined, 4),
                "bm25": round(b_score, 4),
                "trigram": round(t_score, 4),
                "vector": round(v_score, 4),
                "formula": round(f_score, 4),
                "exact_bonus": round(exact_bonus, 4),
            }
            scored.append((combined, breakdown, row))

        scored.sort(key=lambda x: (-x[0], x[2]["id"]))
        hits: list[dict[str, Any]] = []
        disk_cache: dict[str, str | None] = {}
        for _, breakdown, row in scored[: max(1, limit)]:
            obj = self._row_to_object_dict(row, disk_cache=disk_cache)
            hit: dict[str, Any] = {
                "id": obj["id"],
                "reference": obj["reference"],
                "source_status": obj["source_status"],
                "content_sha256": obj["content_sha256"],
                "type": obj["type"],
                "title": obj["title"],
                "domain": obj["domain"],
                "source": obj["source"],
                "score": breakdown,
                "assumptions": obj["assumptions"],
                "predicates": obj["predicates"],
                "quantifiers": obj["quantifiers"],
                "excerpt": obj["statement"]["normalized"][:320],
                "dependencies": obj["dependencies"],
                "proof_refs": obj["proof_refs"],
                "counterexample_refs": obj["counterexample_refs"],
                "verification": obj["verification"],
                "proof_verdict": None,
            }
            if include_graph:
                hit["graph"] = self.graph(obj["id"], depth=1, direction="both")
            hits.append(hit)

        retrieval_stats: dict[str, Any] = {
            "funnel_mode": funnel_mode,
            "total_active_objects": total_active,
            "candidates_considered": len(candidate_rows),
            "candidate_k": effective_k,
            "embedder": q_embedder,
            "embedder_mismatch_count": embedder_mismatch_count,
        }
        return {
            "store_role": STORE_ROLE,
            "query": query,
            "formula_query": formula,
            "bilingual_expansion": bilingual_exp,
            "filters": {
                "types": obj_types or [],
                "domains": domains or [],
                "required_assumptions": sorted(req_preds),
                "exclude_assumptions": sorted(exc_preds),
            },
            "retrieval_stats": retrieval_stats,
            "total_hits": len(scored),
            "hits": hits,
            "warning": "External literature hits are unverified leads until source-checked and assumption-matched; proof_verdict is always null.",
        }

    def check_assumptions(
        self,
        object_id: str,
        model_context: dict[str, Any],
        *,
        target_quantifiers: list[str] | None = None,
        target_statement: str | None = None,
    ) -> dict[str, Any]:
        """Verify whether a retrieved theorem's conditions match the current research model.

        Accepts model_context entries such as:
          {"martingale": "satisfied", "bounded_stopping_time": "unsatisfied",
           "uniformly_integrable": "unproved", "time_domain": "continuous_time"}
        """
        obj = self.get(object_id)
        result = match_conditions(obj["conditions"], model_context or {})
        active_rivals = result.pop("active_rivals")
        manual = result["manual_checks"]
        if not obj["verification"]["source_current"]:
            manual.append(f"Recheck source version: {obj['source_status']}.")

        # Quantifier order check (e.g. pointwise ['forall','exists'] vs uniform ['exists','forall'])
        thm_q = list(obj["quantifiers"])
        tgt_q = list(target_quantifiers) if target_quantifiers else (
            extract_quantifiers(target_statement) if target_statement else []
        )
        quantifier_mismatch: dict[str, Any] | None = None
        if thm_q and tgt_q and thm_q[:len(tgt_q)] != tgt_q:
            quantifier_mismatch = {
                "theorem_quantifiers": thm_q, "target_quantifiers": tgt_q,
                "reason": "A pointwise or parameter-dependent bound cannot justify a uniform bound.",
            }
            if thm_q[:2] != ["forall", "exists"] or tgt_q[:2] != ["exists", "forall"]:
                quantifier_mismatch["reason"] = "Confirm quantifier direction and the binding of each variable."
                manual.append(quantifier_mismatch["reason"])
        elif tgt_q and not thm_q:
            manual.append("No matching theorem quantifiers were extracted.")

        conflict = result["conflicts"] or (
            quantifier_mismatch and thm_q[:2] == ["forall", "exists"] and tgt_q[:2] == ["exists", "forall"]
        )
        if conflict:
            verdict = "INAPPLICABLE"
        elif manual or not obj["predicates"]:
            verdict = "MANUAL_CHECK_REQUIRED"
        elif result["missing_obligations"]:
            verdict = "CONDITIONAL_MISSING_OBLIGATIONS"
        else:
            verdict = "CANDIDATE_APPLICABLE_NEEDS_SOURCE_CHECK"

        recommended_queries = []
        if result["conflicts"] and active_rivals:
            recommended_queries.append(f"{obj['title']} " + " ".join(active_rivals))
        next_actions = list(manual)
        if conflict:
            next_actions.append("Do not apply directly. Find a compatible theorem or prove a bridging lemma.")
        if result["missing_obligations"]:
            next_actions.append(f"Discharge proof obligations before using: {result['missing_obligations']}.")
        if not obj["verification"].get("source_checked"):
            next_actions.append(f"Run verify-source on {obj['reference']} and review the original wording and number.")

        return {
            "object_id": obj["id"], "reference": obj["reference"],
            "theorem_title": obj["title"], "source": obj["source"], "source_status": obj["source_status"],
            "verdict": verdict, "proof_verdict": None,
            **result, "conditions": obj["conditions"], "quantifier_mismatch": quantifier_mismatch,
            "verification": obj["verification"], "counterexample_refs": obj["counterexample_refs"],
            "recommended_queries": recommended_queries, "next_actions": next_actions,
        }

    def verify_source(self, object_id: str, *, mark_checked: bool = False) -> dict[str, Any]:
        """Compare the full extracted span, frozen locator, current revision and disk SHA-256."""
        row = revisions.resolve(self._conn, object_id)
        doc = revisions.document(self._conn, row)
        pages = revisions.source_pages(self._conn, row, doc)
        result = revisions.inspect_source(row, doc, pages, {})
        if mark_checked and not self.read_only and result["status"] == "VERIFIED_EXACT":
            verification = json.loads(row["verification_json"])
            verification["source_checked"] = True
            with self._conn:
                updated = self._conn.execute(
                    "UPDATE objects SET verification_json=? WHERE id=? AND revision="
                    "(SELECT revision FROM documents WHERE doc_id=objects.doc_id)",
                    (json.dumps(verification, ensure_ascii=False), row["id"]),
                )
                if updated.rowcount != 1:
                    raise RuntimeError("Source revision changed during verification, retry with its pinned reference.")
            result["verification"].update(source_checked=True, source_checked_historically=True)

        return {
            "object_id": row["id"], "reference": revisions.reference(row), **result,
            "source": {
                "document_id": doc["doc_id"], "revision": row["revision"], "current_revision": doc["current_revision"],
                "source_path": doc["source_path"], "source_type": doc["source_type"],
                "parser_used": doc["parser_used"], "truncated_document": bool(doc["truncated"]),
                "pdf_page": row["pdf_page"], "pdf_page_end": row["pdf_page_end"],
                "printed_page": row["printed_page"], "line_start": row["line_start"], "line_end": row["line_end"],
                "chapter": row["chapter"], "theorem_number": row["number"], "label": row["label"],
            },
            "proof_verdict": None,
        }

    def packet(self, object_id: str, *, max_bytes: int = 4096) -> dict[str, Any]:
        """Progressive-disclosure compact JSON view respecting a byte budget.

        Never silently drops predicates, quantifiers, verification flags, or counterexample refs.
        """
        obj = self.get(object_id)
        object_id = obj["id"]
        g = self.graph(object_id, depth=1, direction="both")
        neighbors = [n for n in g["nodes"] if n["id"] != object_id]

        core: dict[str, Any] = {
            "store_role": STORE_ROLE,
            "id": obj["id"],
            "reference": obj["reference"],
            "source_status": obj["source_status"],
            "type": obj["type"],
            "title": obj["title"],
            "source": {
                "document_id": obj["source"]["document_id"],
                "revision": obj["source"]["revision"],
                "chapter": obj["source"]["chapter"],
                "theorem_number": obj["source"]["theorem_number"],
                "pdf_page": obj["source"]["pdf_page"],
                "printed_page": obj["source"]["printed_page"],
                "line_start": obj["source"]["line_start"],
                "line_end": obj["source"]["line_end"],
            },
            "predicates": obj["predicates"],
            "quantifiers": obj["quantifiers"],
            "assumptions": obj["assumptions"],
            "conclusion": obj["conclusion"],
            "proof_refs": obj["proof_refs"],
            "counterexample_refs": obj["counterexample_refs"],
            "verification": obj["verification"],
            "proof_verdict": None,
            "statement_preview": obj["statement"]["normalized"][:600],
            "one_hop_neighbors": [],
            "complete_one_hop": True,
            "expand_via": f"get {object_id}",
        }

        included: list[dict[str, Any]] = []
        complete = True
        for nb in neighbors:
            candidate = {
                "id": nb["id"],
                "type": nb["type"],
                "title": nb["title"],
                "pdf_page": nb["pdf_page"],
                "predicates": nb["predicates"],
            }
            trial = dict(core)
            trial["one_hop_neighbors"] = included + [candidate]
            if len(json.dumps(trial, ensure_ascii=False).encode("utf-8")) <= max_bytes:
                included.append(candidate)
            else:
                complete = False
        core["one_hop_neighbors"] = included
        core["complete_one_hop"] = complete
        if not complete:
            core["omitted_neighbor_ids"] = [n["id"] for n in neighbors[len(included) :]]
        core["packet_bytes"] = len(json.dumps(core, ensure_ascii=False).encode("utf-8"))
        return core

    def stats(self) -> dict[str, Any]:
        docs = self._conn.execute("SELECT * FROM documents ORDER BY doc_id").fetchall()
        type_rows = self._conn.execute(
            "SELECT obj_type, COUNT(*) AS c FROM objects o JOIN documents d "
            "ON o.doc_id=d.doc_id AND o.revision=d.revision GROUP BY obj_type ORDER BY obj_type"
        ).fetchall()
        edge_cnt = self._conn.execute(
            "SELECT COUNT(*) AS c FROM edges e JOIN objects o ON e.src_id=o.id "
            "JOIN documents d ON o.doc_id=d.doc_id AND o.revision=d.revision"
        ).fetchone()["c"]
        page_cnt = self._conn.execute("SELECT COUNT(*) AS c FROM pages").fetchone()["c"]
        truncated = [d["doc_id"] for d in docs if d["truncated"]]
        version = int(self._conn.execute("SELECT value FROM kb_meta WHERE key='schema_version'").fetchone()[0])
        archived = self._conn.execute("SELECT COUNT(*) FROM archived_documents").fetchone()[0] if version > 1 else 0
        embedder_rows = self._conn.execute(
            "SELECT v.embedder, COUNT(*) AS c FROM vectors v "
            "JOIN objects o ON o.id=v.object_id "
            "JOIN documents d ON o.doc_id=d.doc_id AND o.revision=d.revision "
            "GROUP BY v.embedder ORDER BY v.embedder"
        ).fetchall()
        return {
            "store_role": STORE_ROLE,
            "schema_version": version,
            "archived_revisions_count": archived,
            "db_path": str(self.db_path),
            "active_embedder": self.embedder.name,
            "vector_embedders": {r["embedder"]: r["c"] for r in embedder_rows},
            "documents_count": len(docs),
            "pages_count": page_cnt,
            "objects_count": sum(r["c"] for r in type_rows),
            "edges_count": edge_cnt,
            "objects_by_type": {r["obj_type"]: r["c"] for r in type_rows},
            "truncated_documents": truncated,
            "documents": [
                {
                    "doc_id": d["doc_id"],
                    "title": d["title"],
                    "source_type": d["source_type"],
                    "parser_used": d["parser_used"],
                    "page_count": d["page_count"],
                    "pages_parsed": d["pages_parsed"],
                    "truncated": bool(d["truncated"]),
                    "revision": d["revision"],
                }
                for d in docs
            ],
        }

    def audit(self) -> dict[str, Any]:
        """Audit KB health: truncated textbooks, stale source files, orphan proofs, unreviewed claims."""
        issues: list[dict[str, Any]] = []
        docs = self._conn.execute("SELECT * FROM documents").fetchall()
        disk_cache: dict[str, str | None] = {}
        for d in docs:
            if d["truncated"]:
                issues.append(
                    {
                        "severity": "WARNING",
                        "code": "TRUNCATED_DOCUMENT",
                        "doc_id": d["doc_id"],
                        "detail": f"Only {d['pages_parsed']}/{d['page_count']} pages parsed.",
                    }
                )
            p = Path(d["source_path"])
            disk_cache[str(p)] = sha256_bytes(p.read_bytes()) if p.is_file() else None
            if not p.is_file():
                issues.append(
                    {
                        "severity": "INFO",
                        "code": "SOURCE_FILE_MISSING",
                        "doc_id": d["doc_id"],
                        "detail": f"Original file not found at {d['source_path']}.",
                    }
                )
            elif disk_cache[str(p)] != d["sha256"]:
                issues.append(
                    {
                        "severity": "WARNING",
                        "code": "SOURCE_FILE_MODIFIED",
                        "doc_id": d["doc_id"],
                        "detail": f"File changed on disk since revision {d['revision']}; re-ingest with --update.",
                    }
                )

        orphan_proofs = self._conn.execute(
            """
            SELECT o.id, o.doc_id FROM objects o JOIN documents d ON o.doc_id=d.doc_id AND o.revision=d.revision
            WHERE o.obj_type = 'proof'
              AND NOT EXISTS (SELECT 1 FROM edges e WHERE e.src_id = o.id AND e.edge_type = 'proves')
            """
        ).fetchall()
        for op in orphan_proofs:
            issues.append(
                {
                    "severity": "INFO",
                    "code": "ORPHAN_PROOF",
                    "object_id": op["id"],
                    "doc_id": op["doc_id"],
                    "detail": "Proof block not linked to a parent theorem/lemma.",
                }
            )

        unreviewed_cnt = 0
        for row in self._conn.execute(
            "SELECT o.* FROM objects o JOIN documents d ON o.doc_id=d.doc_id AND o.revision=d.revision"
        ):
            if (not json.loads(row["verification_json"]).get("source_checked")
                    or not self._row_to_object_dict(row, disk_cache=disk_cache)["verification"]["source_checked"]):
                unreviewed_cnt += 1

        return {
            "store_role": STORE_ROLE,
            "ok": not any(i["severity"] == "ERROR" for i in issues),
            "issues_count": len(issues),
            "unverified_source_objects": unreviewed_cnt,
            "issues": issues,
        }
