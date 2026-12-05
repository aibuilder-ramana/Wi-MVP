"""The worker's own model call for deadline extraction. wi_nudges has no
LangGraph agent in its process, so it builds the same plain completion
client wi_connectors uses (llm_gateway) from the shared LLM settings.

It fails CLOSED: a missing key, a missing model, or the "offline" template
provider (which answers with prose, not JSON) is a configuration error that
is reported, never an answer the extractor could mistake for "no deadline".
"""
import asyncio
import logging
from typing import Optional

from llm_gateway.clients import acomplete
from llm_gateway.usage import LLMUsage
from wi_common.config import get_settings

from .detect import JSON_MODE, ExtractionError

logger = logging.getLogger("wi_nudges.deadlines.llm")

MAX_TOKENS = 400
SUPPORTED_PROVIDERS = ("openai", "anthropic")


def model_name() -> str:
    return get_settings().llm.model


def config_problem() -> str | None:
    """Why deadline extraction cannot run with the current settings, or None.
    Checked at worker start and again on every call."""
    cfg = get_settings().llm
    if cfg.provider not in SUPPORTED_PROVIDERS:
        return f"LLM_PROVIDER is {cfg.provider!r}; deadline extraction needs one of {', '.join(SUPPORTED_PROVIDERS)}"
    if not cfg.model:
        return "LLM_MODEL is not set"
    if not cfg.api_key:
        return f"the API key for provider {cfg.provider!r} is not set"
    return None


async def complete(system: str, user: str, usage: LLMUsage) -> str:
    problem = config_problem()
    if problem:
        raise ExtractionError("config", problem)
    from llm_gateway.clients import build_client

    cfg = get_settings().llm
    client = build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=usage)
    return await acomplete(client, system, user, MAX_TOKENS, JSON_MODE, 0.0)
