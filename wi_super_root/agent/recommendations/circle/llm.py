"""Small LLM helpers for the expertise pipeline - deliberately not reusing
wi_rag.answer.helpers's private _fast_client, so this subpackage
stays self-contained (see the module's own docstring for why it's kept
separate from the answer pipeline).
"""
import asyncio
from typing import Any

from llm_gateway.clients import LLMClient, build_client
from llm_gateway.usage import LLMUsage

from ..config import get_settings


def _fast_client(usage: LLMUsage) -> LLMClient:
    cfg = get_settings().llm
    return build_client(cfg.provider, cfg.fast_model or cfg.model, cfg.api_key, cfg.base_url, usage=usage)


async def complete(
    system_prompt: str, user_prompt: str, max_tokens: int, response_format: dict[str, Any] | None = None,
    *, usage: LLMUsage,
) -> str:
    client = _fast_client(usage)
    temperature = get_settings().query.llm_temperature
    return await asyncio.to_thread(
        client.complete, system_prompt, user_prompt, max_tokens, response_format, temperature,
    )
