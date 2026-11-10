"""Embeddings backend: real OpenAI embeddings when a caller passes an
api_key, deterministic feature-hashing fallback otherwise. Takes api_key/
model as explicit arguments - see llm_client.build_client for why nothing
here reads an environment variable itself.
"""
import asyncio
import hashlib
import math
import re
from typing import List, Optional, Tuple

from .. import budget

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


async def get_embeddings(
    texts: List[str], api_key: Optional[str] = None, model: str = "text-embedding-3-small"
) -> Tuple[List[List[float]], str]:
    """Return (embeddings, model_name_actually_used)."""
    if not texts:
        return [], "none"
    if api_key:
        return await _openai_embeddings(texts, model, api_key), model
    return [feature_hash_embedding(t) for t in texts], f"feature-hash-{DEFAULT_DIM}"


async def _openai_embeddings(texts: List[str], model: str, api_key: str) -> List[List[float]]:
    from openai import AsyncOpenAI

    await asyncio.to_thread(budget.ensure_within_budget)
    client = AsyncOpenAI(api_key=api_key)
    response = await client.embeddings.create(model=model, input=texts)
    usage = getattr(response, "usage", None)
    if usage is not None:
        await asyncio.to_thread(budget.record_usage, model, usage.prompt_tokens, 0)
    by_index = sorted(response.data, key=lambda item: item.index)
    return [item.embedding for item in by_index]
