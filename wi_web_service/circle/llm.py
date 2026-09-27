"""Same client-construction pattern as wi_super_root/expertise/llm.py -
duplicated for the same cross-service reason documented in
wi_web_service/circle/__init__.py's docstring. Deliberately temperature=0:
topic resolution should return the same weights for the same question, not
drift call to call.
"""
import asyncio

from llm_gateway.clients import LLMClient, build_client

from wi_data_access.config import get_settings as get_data_access_settings


def _fast_client() -> LLMClient:
    cfg = get_data_access_settings().llm
    return build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url)


async def complete(system_prompt: str, user_prompt: str, max_tokens: int) -> str:
    client = _fast_client()
    return await asyncio.to_thread(client.complete, system_prompt, user_prompt, max_tokens, None, 0.0)
