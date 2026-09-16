"""Embeddings backend: real OpenAI embeddings when OPENAI_API_KEY is set,
deterministic feature-hashing fallback otherwise - same graceful-degradation
pattern as clients/llm_client.get_default_client() for chat.
"""
import hashlib
import math
import os
import re
from typing import List, Tuple

DEFAULT_DIM = 384


def feature_hash_embedding(text: str, dim: int = DEFAULT_DIM) -> List[float]:
    """Deterministic, no-network fallback - not semantically meaningful, see module docstring."""
    vec = [0.0] * dim
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    if not tokens:
        return vec
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[bucket] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


async def get_embeddings(texts: List[str]) -> Tuple[List[List[float]], str]:
    """Return (embeddings, model_name_actually_used)."""
    if not texts:
        return [], "none"
    if os.environ.get("OPENAI_API_KEY"):
        model = os.environ.get("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
        return await _openai_embeddings(texts, model), model
    return [feature_hash_embedding(t) for t in texts], f"feature-hash-{DEFAULT_DIM}"


async def _openai_embeddings(texts: List[str], model: str) -> List[List[float]]:
    from openai import AsyncOpenAI

    client = AsyncOpenAI()
    response = await client.embeddings.create(model=model, input=texts)
    by_index = sorted(response.data, key=lambda item: item.index)
    return [item.embedding for item in by_index]
