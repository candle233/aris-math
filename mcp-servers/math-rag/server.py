#!/usr/bin/env python3
"""Math RAG MCP Server for ARIS-Math (`aris-knowledge`).

Zero external dependencies: pure Python stdio JSON-RPC 2.0 MCP server supporting
both Content-Length framing and NDJSON framing (matching ARIS's built-in MCP servers).

Exposes the external mathematical knowledge base (`tools/math_rag/`) as compact MCP
tools so any domain plugin (finance, optimization, analysis, Lean 4) can query a
single shared textbook/paper theorem index while keeping internal research memory
strictly separated.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.math_rag.schema import StoreSeparationError  # noqa: E402
from tools.math_rag.store import KnowledgeStore  # noqa: E402

SERVER_NAME = os.environ.get("MATH_RAG_SERVER_NAME", "math-rag")
SERVER_VERSION = "0.2.0"
DEFAULT_DB_PATH = os.environ.get("MATH_RAG_DB", ".aris/knowledge/math_kb.sqlite")

_stdio_initialized = False
_use_ndjson = False


def _init_stdio() -> None:
    global _stdio_initialized
    if _stdio_initialized:
        return
    sys.stdout = os.fdopen(sys.stdout.fileno(), "wb", buffering=0)
    sys.stdin = os.fdopen(sys.stdin.fileno(), "rb", buffering=0)
    _stdio_initialized = True


def send_response(response: dict[str, Any]) -> None:
    payload = json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if _use_ndjson:
        sys.stdout.write(payload + b"\n")
    else:
        header = f"Content-Length: {len(payload)}\r\n\r\n".encode("utf-8")
        sys.stdout.write(header + payload)
    sys.stdout.flush()


def read_message() -> dict[str, Any] | None:
    global _use_ndjson
    line = sys.stdin.readline()
    if not line:
        return None
    stripped = line.strip()
    if stripped.startswith(b"{"):
        _use_ndjson = True
        return json.loads(stripped.decode("utf-8"))
    headers: dict[str, str] = {}
    while line and line not in (b"\r\n", b"\n"):
        if b":" in line:
            k, v = line.decode("utf-8", errors="replace").split(":", 1)
            headers[k.strip().lower()] = v.strip()
        line = sys.stdin.readline()
    length = int(headers.get("content-length", "0"))
    if length <= 0:
        return None
    body = sys.stdin.read(length)
    return json.loads(body.decode("utf-8")) if body else None


def tool_ok(request_id: Any, data: dict[str, Any]) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "result": {
            "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
            "isError": False,
        },
    }


def tool_error(request_id: Any, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "result": {
            "content": [{"type": "text", "text": message}],
            "isError": True,
        },
    }


OBJECT_ID_SCHEMA = {
    "type": "string",
    "description": "Version-specific object ID or full reference returned by kb_search (doc@revision/id#content_sha256).",
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "kb_ingest",
        "description": "Ingest a LaTeX (.tex), PDF textbook/paper, Markdown, MinerU JSON, or Docling JSON file into the external mathematical knowledge base (full pages by default, no 3/50-page truncation).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to local document file."},
                "db_path": {"type": "string", "description": "Optional SQLite KB path (defaults to MATH_RAG_DB)."},
                "doc_id": {"type": "string", "description": "Optional stable document ID."},
                "title": {"type": "string"},
                "authors": {"type": "array", "items": {"type": "string"}},
                "year": {"type": "integer"},
                "edition": {"type": "string"},
                "domains": {"type": "array", "items": {"type": "string"}},
                "parser": {"type": "string", "enum": ["auto", "pymupdf", "pypdf", "pdfplumber", "mineru", "docling"]},
                "max_pages": {"type": "integer", "minimum": 1},
                "update": {"type": "boolean"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "kb_search",
        "description": "Hybrid theorem-level search (BM25 + trigram + bilingual Chinese/English semantic vector + formula structure + type/domain/assumption filters).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "db_path": {"type": "string"},
                "types": {"type": "array", "items": {"type": "string"}},
                "domains": {"type": "array", "items": {"type": "string"}},
                "required_assumptions": {"type": "array", "items": {"type": "string"}},
                "exclude_assumptions": {"type": "array", "items": {"type": "string"}},
                "formula": {"type": "string"},
                "limit": {"type": "integer"},
                "candidate_k": {"type": "integer", "minimum": 0, "description": "Stage-1 pre-filter shortlist size (default 300; 0 for exhaustive scan)."},
                "include_graph": {"type": "boolean"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "kb_get",
        "description": "Fetch full structured theorem/definition/proof record by ID, optionally including verbatim source pages.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_id": OBJECT_ID_SCHEMA,
                "db_path": {"type": "string"},
                "include_source_page": {"type": "boolean"},
            },
            "required": ["object_id"],
        },
    },
    {
        "name": "kb_packet",
        "description": "Progressive-disclosure compact JSON view bounded by UTF-8 bytes; preserves predicates, quantifiers, and counterexample refs while listing 1-hop expandable neighbor IDs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_id": OBJECT_ID_SCHEMA,
                "db_path": {"type": "string"},
                "max_bytes": {"type": "integer"},
            },
            "required": ["object_id"],
        },
    },
    {
        "name": "kb_graph",
        "description": "Traverse mathematical dependency graph (upstream definitions/assumptions/lemmas, downstream dependents, linked proofs, remarks, and counterexamples).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_id": OBJECT_ID_SCHEMA,
                "db_path": {"type": "string"},
                "depth": {"type": "integer"},
                "direction": {"type": "string", "enum": ["in", "out", "both"]},
            },
            "required": ["object_id"],
        },
    },
    {
        "name": "kb_check_assumptions",
        "description": "Check whether a retrieved theorem's conditions and quantifier order legally match the current research model; identifies conflicts, missing proof obligations, and alternative queries.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_id": OBJECT_ID_SCHEMA,
                "model_context": {
                    "type": "object",
                    "description": "Predicate names mapped to statuses or bound facts with status, subject, scope and any limit. One-way implications require matching bindings.",
                },
                "target_quantifiers": {"type": "array", "items": {"type": "string"}},
                "target_statement": {"type": "string"},
                "db_path": {"type": "string"},
            },
            "required": ["object_id", "model_context"],
        },
    },
    {
        "name": "kb_verify_source",
        "description": "Check full extracted text, locator, active revision and disk SHA-256. Review OCR, numbering and meaning manually.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_id": OBJECT_ID_SCHEMA,
                "mark_checked": {"type": "boolean"},
                "db_path": {"type": "string"},
            },
            "required": ["object_id"],
        },
    },
    {
        "name": "kb_stats",
        "description": "Return document, page, object-type, and truncation statistics for the external math KB.",
        "inputSchema": {
            "type": "object",
            "properties": {"db_path": {"type": "string"}},
        },
    },
    {
        "name": "kb_audit",
        "description": "Audit the external math KB for truncated textbooks, stale disk files, orphan proofs, and unverified extractions.",
        "inputSchema": {
            "type": "object",
            "properties": {"db_path": {"type": "string"}},
        },
    },
]


def _resolve_db(args: dict[str, Any]) -> str:
    val = str(args.get("db_path") or "").strip()
    return val or DEFAULT_DB_PATH


def handle_tool_call(name: str, args: dict[str, Any], request_id: Any) -> dict[str, Any]:
    db_path = _resolve_db(args)
    read_only = name not in ("kb_ingest",) and not (name == "kb_verify_source" and bool(args.get("mark_checked")))
    try:
        with KnowledgeStore(db_path, read_only=read_only) as store:
            if name == "kb_ingest":
                data = store.ingest(
                    args["path"],
                    doc_id=args.get("doc_id"),
                    title=args.get("title"),
                    authors=args.get("authors"),
                    year=args.get("year"),
                    edition=args.get("edition"),
                    domains=args.get("domains"),
                    parser=args.get("parser", "auto"),
                    max_pages=args.get("max_pages"),
                    update=bool(args.get("update", False)),
                )
            elif name == "kb_search":
                data = store.search(
                    args["query"],
                    obj_types=args.get("types"),
                    domains=args.get("domains"),
                    required_assumptions=args.get("required_assumptions"),
                    exclude_assumptions=args.get("exclude_assumptions"),
                    formula=args.get("formula"),
                    limit=int(args.get("limit", 10)),
                    include_graph=bool(args.get("include_graph", False)),
                    candidate_k=int(args.get("candidate_k", 300)),
                )
            elif name == "kb_get":
                data = store.get(args["object_id"], include_source_page=bool(args.get("include_source_page", False)))
            elif name == "kb_packet":
                data = store.packet(args["object_id"], max_bytes=int(args.get("max_bytes", 4096)))
            elif name == "kb_graph":
                data = store.graph(
                    args["object_id"],
                    depth=int(args.get("depth", 1)),
                    direction=str(args.get("direction", "both")),
                )
            elif name == "kb_check_assumptions":
                data = store.check_assumptions(
                    args["object_id"],
                    args["model_context"],
                    target_quantifiers=args.get("target_quantifiers"),
                    target_statement=args.get("target_statement"),
                )
            elif name == "kb_verify_source":
                data = store.verify_source(args["object_id"], mark_checked=bool(args.get("mark_checked", False)))
            elif name == "kb_stats":
                data = store.stats()
            elif name == "kb_audit":
                data = store.audit()
            else:
                return tool_error(request_id, f"Unknown tool: {name}")
        return tool_ok(request_id, data)
    except (StoreSeparationError, FileNotFoundError, KeyError, ValueError, RuntimeError) as exc:
        return tool_error(request_id, f"{type(exc).__name__}: {exc}")


def handle_request(request: dict[str, Any]) -> dict[str, Any] | None:
    request_id = request.get("id")
    method = request.get("method", "")
    params = request.get("params") or {}

    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments", {})
        if not isinstance(args, dict):
            return tool_error(request_id, "tool arguments must be an object")
        return handle_tool_call(name, args, request_id)
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": -32601, "message": f"Unknown method: {method}"},
    }


def main() -> int:
    _init_stdio()
    while True:
        req = read_message()
        if req is None:
            return 0
        resp = handle_request(req)
        if resp is not None:
            send_response(resp)


if __name__ == "__main__":
    raise SystemExit(main())
