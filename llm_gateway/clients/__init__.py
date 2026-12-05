"""Pluggable LLM backends for the gateway - this is the SDK surface other
Wi services import directly (see wi_rag.graph's Graphiti adapters),
not just what ../main.py's HTTP endpoints call internally.
"""
from .embeddings import get_embeddings
from .llm_client import (
    AnthropicLLMClient,
    LLMClient,
    OfflineTemplateLLMClient,
    OpenAIChatLLMClient,
    TranscriptionUnavailable,
    acomplete,
    atranscribe,
    build_client,
    split_system_and_prompt,
)

__all__ = [
    "LLMClient",
    "OfflineTemplateLLMClient",
    "AnthropicLLMClient",
    "OpenAIChatLLMClient",
    "acomplete",
    "atranscribe",
    "TranscriptionUnavailable",
    "build_client",
    "get_embeddings",
    "split_system_and_prompt",
]
