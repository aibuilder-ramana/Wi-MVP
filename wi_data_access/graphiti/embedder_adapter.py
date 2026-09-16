"""See /ARCHITECTURE.md (repo root) for design rationale."""
from typing import Iterable

from graphiti_core.embedder.client import EmbedderClient
from llm_gateway.clients import get_embeddings


class GatewaySDKEmbedder(EmbedderClient):
    async def create(
        self, input_data: str | list[str] | Iterable[int] | Iterable[Iterable[int]]
    ) -> list[float]:
        text = input_data if isinstance(input_data, str) else str(input_data)
        embeddings, _ = await get_embeddings([text])
        return embeddings[0]

    async def create_batch(self, input_data_list: list[str]) -> list[list[float]]:
        embeddings, _ = await get_embeddings(input_data_list)
        return embeddings
