"""See /docs/architecture/ARCHITECTURE.md for design rationale."""
from typing import Iterable

from graphiti_core.embedder.client import EmbedderClient

from llm_gateway.clients import get_embeddings
from llm_gateway.usage import current_usage
from wi_common.config import get_settings


class GatewaySDKEmbedder(EmbedderClient):
    """Graphiti calls this itself; usage comes from the GraphService scope."""

    async def create(
        self, input_data: str | list[str] | Iterable[int] | Iterable[Iterable[int]]
    ) -> list[float]:
        text = input_data if isinstance(input_data, str) else str(input_data)
        cfg = get_settings().llm
        embeddings, _ = await get_embeddings([text], cfg.embedding_api_key, cfg.embedding_model, usage=current_usage())
        return embeddings[0]

    async def create_batch(self, input_data_list: list[str]) -> list[list[float]]:
        cfg = get_settings().llm
        embeddings, _ = await get_embeddings(
            input_data_list, cfg.embedding_api_key, cfg.embedding_model, usage=current_usage(),
        )
        return embeddings
