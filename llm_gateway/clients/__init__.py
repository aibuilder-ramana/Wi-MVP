"""Pluggable LLM backends for the gateway - this is the SDK surface other
Wi services import directly (see wi_data_access.graphiti's Graphiti adapters),
not just what ../main.py's HTTP endpoints call internally.
"""
from .embeddings import get_embeddings
from .llm_client import (
    LLMClient,
    OfflineTemplateLLMClient,
    AnthropicLLMClient,
    OpenAIChatLLMClient,
    BridgeLLMClient,
    ControlPlaneLLMClient,
    ControlPlaneWithFallbackLLMClient,
    get_default_client,
    split_system_and_prompt,
)

__all__ = [
    "LLMClient",
    "OfflineTemplateLLMClient",
    "AnthropicLLMClient",
    "OpenAIChatLLMClient",
    "BridgeLLMClient",
    "ControlPlaneLLMClient",
    "ControlPlaneWithFallbackLLMClient",
    "get_default_client",
    "get_embeddings",
    "split_system_and_prompt",
]
