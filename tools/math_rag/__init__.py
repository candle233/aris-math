"""ARIS-Math External Mathematical Knowledge Base & Theorem-Level Hybrid RAG.

Strictly separated from internal research memory (`memory.py` / `.aris/wiki/`).
Stores immutable excerpts from external mathematical literature (LaTeX sources,
PDF textbooks/papers, MinerU/Docling exports, Markdown lecture notes) indexed by
mathematical objects (Definition, Assumption, Lemma, Theorem, Proof, Remark,
Counterexample), dependency edges, bilingual hybrid vectors, and formula tokens.
"""

from .schema import (
    OBJECT_TYPES,
    SCHEMA_VERSION,
    STORE_ROLE,
    StoreSeparationError,
)
from .parsers import parse_document
from .store import KnowledgeStore

__all__ = [
    "KnowledgeStore",
    "OBJECT_TYPES",
    "SCHEMA_VERSION",
    "STORE_ROLE",
    "StoreSeparationError",
    "parse_document",
]
