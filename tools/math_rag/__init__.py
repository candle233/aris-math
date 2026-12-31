"""ARIS-Math External Mathematical Knowledge Base & Theorem-Level Hybrid RAG.

Strictly separated from internal research memory (`memory.py` / `.aris/wiki/`).
Stores immutable excerpts from external mathematical literature (LaTeX sources,
PDF textbooks/papers, MinerU/Docling exports, Markdown lecture notes) indexed by
mathematical objects (Definition, Assumption, Lemma, Theorem, Proof, Remark,
Counterexample), dependency edges, bilingual hybrid vectors, and formula tokens.
"""

from .embeddings import EmbedderSpec, make_http_embedder, resolve_embedder
from .schema import (
    OBJECT_TYPES,
    SCHEMA_VERSION,
    STORE_ROLE,
    StoreSeparationError,
)
from .parsers import parse_document
from .store import KnowledgeStore

__all__ = [
    "EmbedderSpec",
    "KnowledgeStore",
    "OBJECT_TYPES",
    "SCHEMA_VERSION",
    "STORE_ROLE",
    "StoreSeparationError",
    "make_http_embedder",
    "parse_document",
    "resolve_embedder",
]
