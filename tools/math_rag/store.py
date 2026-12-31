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

from .parsers import parse_document
from .schema import (
    DocumentRecord,
    EdgeRecord,
    EXCLUSIVE_PREDICATE_PAIRS,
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
        embed_fn: Callable[[str], dict[str, float]] | None = None,
        read_only: bool = False,
    ) -> None:
        self.db_path = Path(db_path)
        self.embed_fn = embed_fn
        self.read_only = read_only
        self._conn = self._open_and_validate()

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
            (STORE_ROLE, str(SCHEMA_VERSION), utc_now()),
        )
        conn.commit()

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "KnowledgeStore":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def _compute_vec(self, text: str, formula_tokens: list[str]) -> tuple[dict[str, float], str]:
        if self.embed_fn is not None:
            return self.embed_fn(text), "custom"
        return compute_sparse_vector(text, formula_tokens=formula_tokens), "builtin-bilingual-sparse-v1"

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

        existing = self._conn.execute(
            "SELECT doc_id, sha256, revision FROM documents WHERE doc_id = ?",
            (doc.doc_id,),
        ).fetchone()
        if existing is not None:
            if existing["sha256"] == doc.sha256 and not update:
                obj_cnt = self._conn.execute(
                    "SELECT COUNT(*) AS c FROM objects WHERE doc_id = ?", (doc.doc_id,)
                ).fetchone()["c"]
                return {
                    "status": "unchanged",
                    "doc_id": doc.doc_id,
                    "revision": existing["revision"],
                    "sha256": doc.sha256,
                    "objects_count": obj_cnt,
                    "page_count": doc.page_count,
                    "pages_parsed": doc.pages_parsed,
                    "truncated": doc.truncated,
                    "parser_used": doc.parser_used,
                }
            if not update:
                raise ValueError(
                    f"Document '{doc.doc_id}' already exists with different content (sha256={existing['sha256'][:12]}). "
                    "Pass update=True to ingest a new revision."
                )
            doc.revision = int(existing["revision"]) + 1
            # Clean old FTS rows for this document before replacing objects
            old_ids = [
                r["id"]
                for r in self._conn.execute("SELECT id FROM objects WHERE doc_id = ?", (doc.doc_id,)).fetchall()
            ]
            for oid in old_ids:
                self._conn.execute("DELETE FROM objects_fts WHERE object_id = ?", (oid,))
                self._conn.execute("DELETE FROM objects_trigram WHERE object_id = ?", (oid,))
            self._conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc.doc_id,))

        self._insert_parsed(doc, pages, objects, edges)
        return {
            "status": "updated" if existing is not None else "ingested",
            "doc_id": doc.doc_id,
            "revision": doc.revision,
            "source_type": doc.source_type,
            "parser_used": doc.parser_used,
            "sha256": doc.sha256,
            "page_count": doc.page_count,
            "pages_parsed": doc.pages_parsed,
            "truncated": doc.truncated,
            "objects_count": len(objects),
            "edges_count": len(edges),
            "object_type_counts": self._count_types(objects),
        }

    def _count_types(self, objects: list[MathObjectRecord]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for o in objects:
            counts[o.obj_type] = counts.get(o.obj_type, 0) + 1
        return counts

    def _insert_parsed(
        self,
        doc: DocumentRecord,
        pages: list[PageRecord],
        objects: list[MathObjectRecord],
        edges: list[EdgeRecord],
    ) -> None:
        now = utc_now()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO documents(
                    doc_id, source_type, source_path, sha256, title, authors_json, year, edition,
                    domains_json, page_count, pages_parsed, truncated, parser_used, ingested_at, revision
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                        verification_json, content_sha256, revision
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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

    def _row_to_object_dict(self, row: sqlite3.Row, doc_row: sqlite3.Row | None = None) -> dict[str, Any]:
        if doc_row is None:
            doc_row = self._conn.execute("SELECT * FROM documents WHERE doc_id = ?", (row["doc_id"],)).fetchone()
        return {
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
            "verification": json.loads(row["verification_json"]),
            "content_sha256": row["content_sha256"],
            "store_role": STORE_ROLE,
            "proof_verdict": None,
        }

    def get(self, object_id: str, *, include_source_page: bool = False) -> dict[str, Any]:
        row = self._conn.execute("SELECT * FROM objects WHERE id = ?", (object_id,)).fetchone()
        if row is None:
            raise KeyError(f"Math object not found: {object_id}")
        obj = self._row_to_object_dict(row)
        if include_source_page and row["pdf_page"] is not None:
            p_rows = self._conn.execute(
                "SELECT pdf_page, printed_page, text FROM pages WHERE doc_id = ? AND pdf_page BETWEEN ? AND ? ORDER BY pdf_page",
                (row["doc_id"], row["pdf_page"], row["pdf_page_end"] or row["pdf_page"]),
            ).fetchall()
            obj["source_pages"] = [dict(r) for r in p_rows]
        return obj

    def graph(self, object_id: str, *, depth: int = 1, direction: str = "both") -> dict[str, Any]:
        """Return upstream dependencies, downstream dependents, proofs, remarks, and counterexamples."""
        if self._conn.execute("SELECT 1 FROM objects WHERE id = ?", (object_id,)).fetchone() is None:
            raise KeyError(f"Math object not found: {object_id}")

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
    ) -> dict[str, Any]:
        """Hybrid retrieval: BM25 + Trigram + Bilingual Vector + Formula Structure + Assumption Filters."""
        q_norm = normalize_statement(query)
        bilingual_exp = expand_bilingual_terms(q_norm)
        query_formula_tokens = extract_formula_tokens(formula or query)
        q_vec, _ = self._compute_vec(f"{q_norm} {' '.join(bilingual_exp)}", query_formula_tokens)

        # 1. BM25 score map (FTS5 unicode61)
        bm25_scores: dict[str, float] = {}
        fts_terms = re.findall(r"[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]+", q_norm) + bilingual_exp
        fts_expr = _safe_fts_query(fts_terms)
        if fts_expr:
            try:
                for row in self._conn.execute(
                    "SELECT object_id, bm25(objects_fts) AS rank FROM objects_fts WHERE objects_fts MATCH ? ORDER BY rank LIMIT 80",
                    (fts_expr,),
                ).fetchall():
                    # SQLite bm25() returns negative numbers (more negative = better)
                    raw_bm25 = max(0.0, -float(row["rank"]))
                    bm25_scores[row["object_id"]] = raw_bm25 / (raw_bm25 + 4.0)
            except sqlite3.OperationalError:
                pass

        # 2. Trigram boost for CJK / exact substring queries
        trigram_scores: dict[str, float] = {}
        for seg in _trigram_candidates(q_norm):
            try:
                for row in self._conn.execute(
                    'SELECT object_id FROM objects_trigram WHERE objects_trigram MATCH ? LIMIT 40',
                    (f'"{seg}"',),
                ).fetchall():
                    trigram_scores[row["object_id"]] = max(trigram_scores.get(row["object_id"], 0.0), 0.75)
            except sqlite3.OperationalError:
                pass

        # 3. Scan candidates (with vector & formula scoring) applying metadata/assumption filters
        where_clauses: list[str] = []
        params: list[Any] = []
        if obj_types:
            placeholders = ",".join("?" for _ in obj_types)
            where_clauses.append(f"o.obj_type IN ({placeholders})")
            params.extend([t.lower() for t in obj_types])

        sql = "SELECT o.*, v.vector_json FROM objects o LEFT JOIN vectors v ON v.object_id = o.id"
        if where_clauses:
            sql += " WHERE " + " AND ".join(where_clauses)

        req_preds = {p.lower().strip() for p in (required_assumptions or []) if p.strip()}
        exc_preds = {p.lower().strip() for p in (exclude_assumptions or []) if p.strip()}
        want_domains = {d.lower().strip() for d in (domains or []) if d.strip()}
        q_low = q_norm.lower()

        scored: list[tuple[float, dict[str, Any], sqlite3.Row]] = []
        for row in self._conn.execute(sql, params).fetchall():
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
            vec = json.loads(row["vector_json"]) if row["vector_json"] else {}
            v_score = cosine_similarity(q_vec, vec)

            # Formula structure Jaccard/overlap score
            row_ftoks = set(json.loads(row["formula_tokens_json"]))
            q_ftoks = set(query_formula_tokens)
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
        for _, breakdown, row in scored[: max(1, limit)]:
            obj = self._row_to_object_dict(row)
            hit: dict[str, Any] = {
                "id": obj["id"],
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
        required_preds: list[str] = list(obj["predicates"])

        # Normalize model_context into status_map: predicate -> satisfied|unsatisfied|unproved
        status_map: dict[str, str] = {}
        for raw_k, raw_v in (model_context or {}).items():
            k = str(raw_k).strip().lower()
            if isinstance(raw_v, bool):
                status_map[k] = "satisfied" if raw_v else "unsatisfied"
            elif isinstance(raw_v, str):
                vl = raw_v.strip().lower()
                if vl in ("satisfied", "true", "yes", "proved", "holds", "已满足"):
                    status_map[k] = "satisfied"
                elif vl in ("unsatisfied", "false", "no", "violated", "fails", "未满足", "不满足"):
                    status_map[k] = "unsatisfied"
                elif vl in ("unproved", "unknown", "pending", "open", "尚未证明", "待证", "未知"):
                    status_map[k] = "unproved"
                else:
                    # Value itself names a condition, e.g. time_domain="continuous_time"
                    status_map[vl] = "satisfied"
                    status_map[k] = vl

        # Build conflict lookup from EXCLUSIVE_PREDICATE_PAIRS
        exclusive_of: dict[str, set[str]] = {}
        for a, b in EXCLUSIVE_PREDICATE_PAIRS:
            exclusive_of.setdefault(a, set()).add(b)
            exclusive_of.setdefault(b, set()).add(a)

        satisfied: list[str] = []
        conflicts: list[dict[str, str]] = []
        unverified: list[str] = []

        for pred in required_preds:
            st = status_map.get(pred)
            if st == "satisfied":
                satisfied.append(pred)
                continue
            if st == "unsatisfied":
                conflicts.append(
                    {
                        "predicate": pred,
                        "kind": "explicitly_unsatisfied",
                        "reason": f"Theorem requires '{pred}', which is marked unsatisfied in the current model.",
                    }
                )
                continue
            # Check mutually exclusive active condition in model_context
            rival_hits = [
                other for other in exclusive_of.get(pred, set()) if status_map.get(other) == "satisfied"
            ]
            if rival_hits:
                conflicts.append(
                    {
                        "predicate": pred,
                        "kind": "domain_conflict",
                        "reason": f"Theorem assumes '{pred}', conflicting with current model condition {rival_hits}.",
                    }
                )
                continue
            unverified.append(pred)

        # Also surface any model conditions explicitly marked unproved (e.g. uniformly_integrable)
        model_unproved = [k for k, v in status_map.items() if v == "unproved" and k not in unverified]

        # Quantifier order check (e.g. pointwise ['forall','exists'] vs uniform ['exists','forall'])
        thm_q = list(obj["quantifiers"])
        tgt_q = list(target_quantifiers) if target_quantifiers else (
            extract_quantifiers(target_statement) if target_statement else []
        )
        quantifier_mismatch: dict[str, Any] | None = None
        if thm_q and tgt_q and thm_q[: len(tgt_q)] != tgt_q:
            quantifier_mismatch = {
                "theorem_quantifiers": thm_q,
                "target_quantifiers": tgt_q,
                "reason": (
                    f"Quantifier order mismatch: theorem has {thm_q}, while target requires {tgt_q}. "
                    "Do not upgrade a pointwise/parameter-dependent bound to a uniform bound."
                ),
            }

        # Determine verdict honestly
        if conflicts or quantifier_mismatch:
            verdict = "INAPPLICABLE"
        elif unverified or model_unproved:
            verdict = "CONDITIONAL_MISSING_OBLIGATIONS"
        elif not required_preds:
            verdict = "MANUAL_CHECK_REQUIRED"
        else:
            verdict = "CANDIDATE_APPLICABLE_NEEDS_SOURCE_CHECK"

        recommended_queries: list[str] = []
        if conflicts:
            active_rivals = [
                k for k, v in status_map.items() if v == "satisfied" and k in exclusive_of
            ]
            if active_rivals or model_unproved:
                recommended_queries.append(
                    f"{obj['title']} " + " ".join(sorted(set(active_rivals + model_unproved)))
                )

        next_actions: list[str] = []
        if verdict == "INAPPLICABLE":
            next_actions.append("Do NOT cite or apply this theorem directly; search for a version matching the model's domain/quantifiers or prove a bridging lemma.")
        if unverified or model_unproved:
            next_actions.append(f"Discharge proof obligations before using: {sorted(set(unverified + model_unproved))}.")
        if not obj["verification"].get("source_checked"):
            next_actions.append(f"Run verify-source on {object_id} to confirm theorem wording, edition, and page against the original document.")

        return {
            "object_id": object_id,
            "theorem_title": obj["title"],
            "source": obj["source"],
            "verdict": verdict,
            "proof_verdict": None,
            "satisfied": satisfied,
            "conflicts": conflicts,
            "missing_obligations": sorted(set(unverified + model_unproved)),
            "quantifier_mismatch": quantifier_mismatch,
            "verification": obj["verification"],
            "counterexample_refs": obj["counterexample_refs"],
            "recommended_queries": recommended_queries,
            "next_actions": next_actions,
        }

    def verify_source(self, object_id: str, *, mark_checked: bool = False) -> dict[str, Any]:
        """Verify stored object text against stored verbatim page snapshot and current source file on disk."""
        row = self._conn.execute("SELECT * FROM objects WHERE id = ?", (object_id,)).fetchone()
        if row is None:
            raise KeyError(f"Math object not found: {object_id}")
        doc = self._conn.execute("SELECT * FROM documents WHERE doc_id = ?", (row["doc_id"],)).fetchone()
        assert doc is not None

        page_match = False
        if row["pdf_page"] is not None:
            p_rows = self._conn.execute(
                "SELECT text FROM pages WHERE doc_id = ? AND pdf_page BETWEEN ? AND ? ORDER BY pdf_page",
                (row["doc_id"], row["pdf_page"], row["pdf_page_end"] or row["pdf_page"]),
            ).fetchall()
            joined = normalize_statement(" ".join(r["text"] for r in p_rows))
            needle = normalize_statement(row["original_text"])[:180]
            page_match = bool(needle and needle in joined)
        else:
            p_row = self._conn.execute(
                "SELECT text FROM pages WHERE doc_id = ? AND pdf_page = 1", (row["doc_id"],)
            ).fetchone()
            if p_row is not None:
                needle = row["original_text"].strip()[:180]
                page_match = bool(needle and needle in p_row["text"])

        src_path = Path(doc["source_path"])
        file_status = "MISSING"
        current_sha: str | None = None
        if src_path.is_file():
            current_sha = sha256_bytes(src_path.read_bytes())
            file_status = "MATCH" if current_sha == doc["sha256"] else "MODIFIED_STALE"

        if not page_match:
            status = "EXCERPT_MISMATCH"
        elif file_status == "MISSING":
            status = "SNAPSHOT_OK_SOURCE_FILE_MISSING"
        elif file_status == "MODIFIED_STALE":
            status = "SOURCE_MODIFIED_STALE"
        else:
            status = "VERIFIED_EXACT"

        verification = json.loads(row["verification_json"])
        if mark_checked and not self.read_only and status == "VERIFIED_EXACT":
            verification["source_checked"] = True
            with self._conn:
                self._conn.execute(
                    "UPDATE objects SET verification_json = ? WHERE id = ?",
                    (json.dumps(verification, ensure_ascii=False), object_id),
                )

        return {
            "object_id": object_id,
            "status": status,
            "excerpt_in_stored_snapshot": page_match,
            "disk_file_status": file_status,
            "recorded_sha256": doc["sha256"],
            "current_sha256": current_sha,
            "source": {
                "document_id": doc["doc_id"],
                "source_path": doc["source_path"],
                "source_type": doc["source_type"],
                "parser_used": doc["parser_used"],
                "truncated_document": bool(doc["truncated"]),
                "pdf_page": row["pdf_page"],
                "pdf_page_end": row["pdf_page_end"],
                "printed_page": row["printed_page"],
                "line_start": row["line_start"],
                "line_end": row["line_end"],
                "chapter": row["chapter"],
                "theorem_number": row["number"],
            },
            "verification": verification,
            "proof_verdict": None,
        }

    def packet(self, object_id: str, *, max_bytes: int = 4096) -> dict[str, Any]:
        """Progressive-disclosure compact JSON view respecting a byte budget.

        Never silently drops predicates, quantifiers, verification flags, or counterexample refs.
        """
        obj = self.get(object_id)
        g = self.graph(object_id, depth=1, direction="both")
        neighbors = [n for n in g["nodes"] if n["id"] != object_id]

        core: dict[str, Any] = {
            "store_role": STORE_ROLE,
            "id": obj["id"],
            "type": obj["type"],
            "title": obj["title"],
            "source": {
                "document_id": obj["source"]["document_id"],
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
            "SELECT obj_type, COUNT(*) AS c FROM objects GROUP BY obj_type ORDER BY obj_type"
        ).fetchall()
        edge_cnt = self._conn.execute("SELECT COUNT(*) AS c FROM edges").fetchone()["c"]
        page_cnt = self._conn.execute("SELECT COUNT(*) AS c FROM pages").fetchone()["c"]
        truncated = [d["doc_id"] for d in docs if d["truncated"]]
        return {
            "store_role": STORE_ROLE,
            "schema_version": SCHEMA_VERSION,
            "db_path": str(self.db_path),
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
            if not p.is_file():
                issues.append(
                    {
                        "severity": "INFO",
                        "code": "SOURCE_FILE_MISSING",
                        "doc_id": d["doc_id"],
                        "detail": f"Original file not found at {d['source_path']}.",
                    }
                )
            elif sha256_bytes(p.read_bytes()) != d["sha256"]:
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
            SELECT o.id, o.doc_id FROM objects o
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
        for row in self._conn.execute("SELECT verification_json FROM objects").fetchall():
            v = json.loads(row["verification_json"])
            if not v.get("source_checked"):
                unreviewed_cnt += 1

        return {
            "store_role": STORE_ROLE,
            "ok": not any(i["severity"] == "ERROR" for i in issues),
            "issues_count": len(issues),
            "unverified_source_objects": unreviewed_cnt,
            "issues": issues,
        }
