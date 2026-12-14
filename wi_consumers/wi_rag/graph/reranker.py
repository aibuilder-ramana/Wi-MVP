"""See /docs/architecture/ARCHITECTURE.md for design rationale."""
import asyncio
import logging
import re
from typing import List, Tuple

from graphiti_core.cross_encoder.client import CrossEncoderClient

from llm_gateway.clients import LLMClient, build_client
from llm_gateway.usage import Feature, LLMUsage, current_usage
from wi_common.config import get_settings

logger = logging.getLogger("wi_rag.graph.reranker")

_SCORE_RE = re.compile(r"(\d+(?:\.\d+)?)")

_RERANK_SYSTEM_PROMPT = (
    "Rate how relevant each numbered passage is to the query, each on its "
    "own scale from 0 (irrelevant) to 10 (highly relevant). Respond with "
    "exactly one line per passage, in the same order, each line just the "
    "number and nothing else."
)


def _chunk(items: list[str], size: int) -> list[list[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


class GatewayRerankerClient(CrossEncoderClient):
    async def rank(self, query: str, passages: list[str]) -> list[tuple[str, float]]:
        if not passages:
            return []
        cfg = get_settings().llm
        # Called by Graphiti during search; the user comes from GraphService.search's scope.
        usage = current_usage()
        client = build_client(
            cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=LLMUsage(Feature.RAG_RERANK, usage.user_id),
        )
        batch_size = get_settings().graphiti.rerank_batch_size
        batches = _chunk(passages, batch_size)
        batch_results = await asyncio.gather(
            *[self._score_batch(client, query, batch) for batch in batches]
        )
        scores = [score for batch_scores in batch_results for score in batch_scores]
        results = list(zip(passages, scores, strict=True))
        results.sort(key=lambda item: item[1], reverse=True)
        return results

    async def _score_batch(self, client: LLMClient, query: str, passages: list[str]) -> list[float]:
        try:
            numbered = "\n\n".join(f"{i + 1}. {passage}" for i, passage in enumerate(passages))
            content = await asyncio.to_thread(
                client.complete,
                _RERANK_SYSTEM_PROMPT,
                f"Query: {query}\n\nPassages:\n{numbered}",
                get_settings().graphiti.rerank_max_tokens * len(passages) + 20,
            )
            lines = [line for line in content.strip().splitlines() if line.strip()]
            scores = []
            for line in lines:
                match = _SCORE_RE.search(line)
                scores.append(float(match.group(1)) / 10.0 if match else 0.5)
            if len(scores) < len(passages):
                scores.extend([0.5] * (len(passages) - len(scores)))
            return scores[: len(passages)]
        except Exception:
            logger.warning("reranking failed; every passage scored 0.5", exc_info=True)
            return [0.5] * len(passages)
