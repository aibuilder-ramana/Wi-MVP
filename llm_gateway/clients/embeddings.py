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
from ..usage import LLMUsage
from .llm_client import llm_span

DEFAULT_DIM = 384


def feature_hash_embedding(text: str, dim: int = DEFAULT_DIM) -> list[float]:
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
    texts: list[str], api_key: str | None = None, model: str = "text-embedding-3-small", *, usage: LLMUsage,
) -> tuple[list[list[float]], str]:
    """Return (embeddings, model_name_actually_used)."""
    if not texts:
        return [], "none"
    if api_key:
        return await _openai_embeddings(texts, model, api_key, usage), model
    return [feature_hash_embedding(t) for t in texts], f"feature-hash-{DEFAULT_DIM}"


async def _openai_embeddings(texts: list[str], model: str, api_key: str, usage: LLMUsage) -> list[list[float]]:
    from openai import AsyncOpenAI

    await asyncio.to_thread(budget.ensure_within_budget)
    client = AsyncOpenAI(api_key=api_key)
    with llm_span("embeddings", "openai", model, usage):
        response = await client.embeddings.create(model=model, input=texts)
        token_usage = getattr(response, "usage", None)
        if token_usage is not None:
            await asyncio.to_thread(budget.record_usage, model, token_usage.prompt_tokens, 0, usage=usage)
    by_index = sorted(response.data, key=lambda item: item.index)
    return [item.embedding for item in by_index]
