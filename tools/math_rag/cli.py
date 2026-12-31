#!/usr/bin/env python3
"""Command-line interface for the ARIS-Math External Mathematical Knowledge Base (Hybrid RAG).

Usage examples:
  python3 tools/math_rag/cli.py --db .aris/knowledge/math_kb.sqlite ingest book.tex --domains probability,mathematical_finance
  python3 tools/math_rag/cli.py --db .aris/knowledge/math_kb.sqlite search "可选停时定理 鞅"
  python3 tools/math_rag/cli.py --db .aris/knowledge/math_kb.sqlite check-assumptions DOC-THM-0001 --model '{"martingale":"satisfied","bounded_stopping_time":"unsatisfied","time_domain":"continuous_time"}'
  python3 tools/math_rag/cli.py --db .aris/knowledge/math_kb.sqlite verify-source DOC-THM-0001
  python3 tools/math_rag/cli.py --db .aris/knowledge/math_kb.sqlite packet DOC-THM-0001 --bytes 4096
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Allow direct invocation as `python3 tools/math_rag/cli.py`
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.math_rag.schema import StoreSeparationError  # noqa: E402
from tools.math_rag.store import KnowledgeStore  # noqa: E402

DEFAULT_DB = ".aris/knowledge/math_kb.sqlite"


def _csv_list(val: str | None) -> list[str]:
    if not val:
        return []
    return [item.strip() for item in val.split(",") if item.strip()]


def build_parser() -> argparse.ArgumentParser:
    ref_help = "Version-specific object ID or full reference from search (doc@revision/id#content_sha256)"
    p = argparse.ArgumentParser(
        prog="math-rag",
        description="ARIS-Math External Mathematical Knowledge Base & Theorem-Level Hybrid RAG CLI",
    )
    p.add_argument("--db", default=DEFAULT_DB, help=f"Path to external math KB SQLite DB (default: {DEFAULT_DB})")
    p.add_argument("--embed-url", default=None, help="Optional OpenAI-compatible /v1/embeddings URL (or MATH_RAG_EMBED_URL)")
    p.add_argument("--embed-model", default=None, help="Optional embedding model name (or MATH_RAG_EMBED_MODEL)")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="Initialize an empty external math knowledge base")

    p_ing = sub.add_parser("ingest", help="Ingest a LaTeX, PDF, Markdown, MinerU JSON, or Docling JSON document")
    p_ing.add_argument("path", help="Path to source file")
    p_ing.add_argument("--doc-id", default=None, help="Stable document ID (auto-derived if omitted)")
    p_ing.add_argument("--title", default=None, help="Override document title")
    p_ing.add_argument("--authors", default=None, help="Comma-separated authors")
    p_ing.add_argument("--year", type=int, default=None, help="Publication year")
    p_ing.add_argument("--edition", default=None, help="Book edition or preprint version")
    p_ing.add_argument("--domains", default=None, help="Comma-separated math domains")
    p_ing.add_argument(
        "--parser",
        default="auto",
        choices=("auto", "pymupdf", "pypdf", "pdfplumber", "mineru", "docling"),
        help="PDF parser adapter (default: auto)",
    )
    p_ing.add_argument(
        "--max-pages",
        type=int,
        default=None,
        help="Optional page cap for quick tests (default: None = full document, no 3/50-page truncation)",
    )
    p_ing.add_argument("--update", action="store_true", help="Allow ingesting a new revision for an existing doc_id")

    p_srch = sub.add_parser("search", help="Hybrid theorem-level search (BM25 + bilingual vector + formula + filters)")
    p_srch.add_argument("query", help="Natural-language query (Chinese or English)")
    p_srch.add_argument("--types", default=None, help="Comma-separated object types (e.g. theorem,lemma,definition)")
    p_srch.add_argument("--domains", default=None, help="Comma-separated domains")
    p_srch.add_argument("--require", default=None, help="Comma-separated required predicates")
    p_srch.add_argument("--exclude", default=None, help="Comma-separated excluded predicates")
    p_srch.add_argument("--formula", default=None, help="Optional LaTeX/math formula to boost structural matches")
    p_srch.add_argument("--limit", type=int, default=10, help="Max results (default: 10)")
    p_srch.add_argument("--candidate-k", type=int, default=300, help="Stage-1 candidate shortlist cap (0 = exhaustive, default: 300)")
    p_srch.add_argument("--graph", action="store_true", help="Attach 1-hop dependency graph per hit")

    p_get = sub.add_parser("get", help="Fetch full structured math object by ID")
    p_get.add_argument("object_id", help=ref_help)
    p_get.add_argument("--include-page", action="store_true", help="Include stored verbatim page text")

    p_gr = sub.add_parser("graph", help="Fetch dependency / proof / counterexample neighborhood")
    p_gr.add_argument("object_id", help=ref_help)
    p_gr.add_argument("--depth", type=int, default=1, help="Traversal depth (1..4)")
    p_gr.add_argument("--direction", default="both", choices=("in", "out", "both"))

    p_chk = sub.add_parser("check-assumptions", help="Check whether a theorem's assumptions & quantifiers fit a model")
    p_chk.add_argument("object_id", help=ref_help)
    p_chk.add_argument("--model", required=True, help="JSON object or @path. Bind facts with status, subject, scope and any limit for implications.")
    p_chk.add_argument("--target-quantifiers", default=None, help="Comma-separated target quantifier sequence (e.g. exists,forall)")
    p_chk.add_argument("--target-statement", default=None, help="Optional target claim statement for quantifier extraction")

    p_ver = sub.add_parser("verify-source", help="Check the full extracted span, locator, revision and disk file SHA-256")
    p_ver.add_argument("object_id", help=ref_help)
    p_ver.add_argument("--mark-checked", action="store_true", help="Record verification.source_checked=true when VERIFIED_EXACT")

    p_pkt = sub.add_parser("packet", help="Progressive-disclosure compact JSON view bounded by UTF-8 bytes")
    p_pkt.add_argument("object_id", help=ref_help)
    p_pkt.add_argument("--bytes", type=int, default=4096, help="UTF-8 byte budget (default: 4096)")

    sub.add_parser("stats", help="Show knowledge base document/object/truncation statistics")
    sub.add_parser("audit", help="Audit KB health (truncation, stale files, orphan proofs)")
    sub.add_parser("reindex-vectors", help="Recompute stored vectors with the configured sparse or dense embedder")
    return p


def _load_json_arg(raw: str) -> dict[str, Any]:
    if raw.startswith("@"):
        data = json.loads(Path(raw[1:]).read_text(encoding="utf-8"))
    else:
        data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("--model must decode to a JSON object")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    read_only = args.command in ("search", "get", "graph", "check-assumptions", "packet", "stats", "audit") or (
        args.command == "verify-source" and not args.mark_checked
    )

    try:
        with KnowledgeStore(
            args.db,
            embed_url=args.embed_url,
            embed_model=args.embed_model,
            read_only=read_only,
        ) as store:
            if args.command == "init":
                out = store.stats()
            elif args.command == "ingest":
                out = store.ingest(
                    args.path,
                    doc_id=args.doc_id,
                    title=args.title,
                    authors=_csv_list(args.authors),
                    year=args.year,
                    edition=args.edition,
                    domains=_csv_list(args.domains),
                    parser=args.parser,
                    max_pages=args.max_pages,
                    update=args.update,
                )
            elif args.command == "search":
                out = store.search(
                    args.query,
                    obj_types=_csv_list(args.types) or None,
                    domains=_csv_list(args.domains) or None,
                    required_assumptions=_csv_list(args.require) or None,
                    exclude_assumptions=_csv_list(args.exclude) or None,
                    formula=args.formula,
                    limit=args.limit,
                    include_graph=args.graph,
                    candidate_k=args.candidate_k,
                )
            elif args.command == "get":
                out = store.get(args.object_id, include_source_page=args.include_page)
            elif args.command == "graph":
                out = store.graph(args.object_id, depth=args.depth, direction=args.direction)
            elif args.command == "check-assumptions":
                model_ctx = _load_json_arg(args.model)
                out = store.check_assumptions(
                    args.object_id,
                    model_ctx,
                    target_quantifiers=_csv_list(args.target_quantifiers) or None,
                    target_statement=args.target_statement,
                )
            elif args.command == "verify-source":
                out = store.verify_source(args.object_id, mark_checked=args.mark_checked)
            elif args.command == "packet":
                out = store.packet(args.object_id, max_bytes=args.bytes)
            elif args.command == "stats":
                out = store.stats()
            elif args.command == "audit":
                out = store.audit()
            elif args.command == "reindex-vectors":
                out = store.reindex_vectors()
            else:
                parser.error(f"Unknown command: {args.command}")
                return 2
    except StoreSeparationError as exc:
        print(json.dumps({"error": "STORE_SEPARATION_ERROR", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except (FileNotFoundError, KeyError, ValueError, RuntimeError) as exc:
        print(json.dumps({"error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
