"""Pluggable embedding backends for the external math RAG store.

Pure Python standard library by default:
- Default backend: deterministic bilingual + formula sparse vectors (`builtin-bilingual-sparse-v1`).
- Optional dense backend: any OpenAI-compatible `/v1/embeddings` HTTP endpoint
  (e.g. local `llama-server --embedding`, Ollama, vLLM, or hosted endpoints) via `urllib.request`,
  or any Python callable returning either `dict[str, float]` (sparse) or `Sequence[float]` (dense).
"""

from __future__ import annotations

import json
import math
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Sequence

from .schema import compute_sparse_vector, cosine_similarity

VectorData = dict[str, float] | list[float]
EmbedCallable = Callable[[str], VectorData]

SPARSE_EMBEDDER_NAME = "builtin-bilingual-sparse-v1"


def normalize_dense_vector(values: Sequence[float], *, precision: int = 6) -> list[float]:
    """L2-normalize a dense float vector with deterministic rounding."""
    floats = [float(x) for x in values]
    norm = math.sqrt(sum(x * x for x in floats))
    if norm <= 0.0 or not math.isfinite(norm):
        return []
    return [round(x / norm, precision) for x in floats]


def dense_cosine_similarity(v1: Sequence[float], v2: Sequence[float]) -> float:
    """Cosine similarity for pre-normalized or arbitrary dense vectors of equal length."""
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot = sum(a * b for a, b in zip(v1, v2))
    if dot <= 0.0:
        return 0.0
    # Clamp to [0, 1] for hybrid scoring compatibility with sparse vectors.
    n1 = math.sqrt(sum(a * a for a in v1))
    n2 = math.sqrt(sum(b * b for b in v2))
    if n1 <= 0.0 or n2 <= 0.0:
        return 0.0
    score = dot / (n1 * n2)
    return max(0.0, min(1.0, score))


def vector_cosine(v1: Any, v2: Any) -> float | None:
    """Compute similarity for compatible vector types; return None if incompatible."""
    if isinstance(v1, dict) and isinstance(v2, dict):
        return cosine_similarity(v1, v2)
    if isinstance(v1, list) and isinstance(v2, list):
        if not v1 or not v2 or len(v1) != len(v2):
            return None
        return dense_cosine_similarity(v1, v2)
    return None


@dataclass(frozen=True)
class EmbedderSpec:
    """Resolved vectorization backend."""

    name: str
    is_dense: bool
    fn: Callable[[str, list[str] | None], VectorData]

    def embed(self, text: str, formula_tokens: list[str] | None = None) -> tuple[VectorData, str]:
        vec = self.fn(text, formula_tokens)
        if isinstance(vec, dict):
            return vec, self.name
        if isinstance(vec, (list, tuple)):
            return normalize_dense_vector(vec), self.name
        raise TypeError(f"Embedder '{self.name}' returned unsupported vector type: {type(vec).__name__}")


def make_http_embedder(
    endpoint: str,
    *,
    model: str = "default",
    api_key: str | None = None,
    timeout: float = 15.0,
) -> EmbedderSpec:
    """Create a stdlib HTTP embedder targeting an OpenAI-compatible `/v1/embeddings` API.

    Works with local `llama-server --embedding`, Ollama (`/v1/embeddings`), vLLM, etc.
    """
    url = endpoint.strip()
    if not url:
        raise ValueError("Embedding endpoint URL must not be empty")
    if not (url.startswith("http://") or url.startswith("https://")):
        raise ValueError(f"Unsupported embedding endpoint scheme: {url}")
    if not url.rstrip("/").endswith("/embeddings"):
        url = url.rstrip("/") + "/v1/embeddings" if not url.rstrip("/").endswith("/v1") else url.rstrip("/") + "/embeddings"

    model_name = (model or "default").strip() or "default"
    embedder_id = f"http-dense:{model_name}"

    def _call(text: str, _formula_tokens: list[str] | None = None) -> list[float]:
        payload = json.dumps({"model": model_name, "input": text}, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Embedding HTTP request failed ({url}): {exc}") from exc
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get("data"), list) and data["data"]:
            emb = data["data"][0].get("embedding")
            if isinstance(emb, list) and emb:
                return normalize_dense_vector(emb)
        if isinstance(data, dict) and isinstance(data.get("embedding"), list) and data["embedding"]:
            return normalize_dense_vector(data["embedding"])
        raise RuntimeError(f"Unexpected embedding response shape from {url}")

    return EmbedderSpec(name=embedder_id, is_dense=True, fn=_call)


def resolve_embedder(
    embed_fn: EmbedCallable | None = None,
    *,
    embedder_name: str | None = None,
    embed_url: str | None = None,
    embed_model: str | None = None,
    embed_api_key: str | None = None,
    embed_timeout: float = 15.0,
) -> EmbedderSpec:
    """Resolve the active embedder from explicit arguments or MATH_RAG_EMBED_* env vars."""
    if embed_fn is not None:
        def _wrapped(text: str, _formula_tokens: list[str] | None = None) -> VectorData:
            return embed_fn(text)

        # Infer whether custom callable is dense when name hints it, otherwise detected dynamically.
        name = (embedder_name or "custom").strip() or "custom"
        is_dense = "dense" in name.lower()
        return EmbedderSpec(name=name, is_dense=is_dense, fn=_wrapped)

    url = (embed_url if embed_url is not None else os.environ.get("MATH_RAG_EMBED_URL", "")).strip()
    if url:
        model = (embed_model if embed_model is not None else os.environ.get("MATH_RAG_EMBED_MODEL", "default")).strip()
        api_key = embed_api_key if embed_api_key is not None else os.environ.get("MATH_RAG_EMBED_API_KEY")
        return make_http_embedder(url, model=model or "default", api_key=api_key, timeout=embed_timeout)

    def _sparse(text: str, formula_tokens: list[str] | None = None) -> dict[str, float]:
        return compute_sparse_vector(text, formula_tokens=formula_tokens)

    return EmbedderSpec(name=SPARSE_EMBEDDER_NAME, is_dense=False, fn=_sparse)
