"""V1's extraction step: a narrow, structured LLM call that reads
whatever a search result's title+snippet actually say - never a regex
against LinkedIn's snippet text, which varies in shape and would break
silently the moment Google's formatting changes (same "no regex
extraction" rule this codebase already follows elsewhere for field
extraction).
"""
import asyncio
import json
import logging

from llm_gateway.clients import build_client
from wi_data_access.config import get_settings as get_data_access_settings

from .search import SearchResult

logger = logging.getLogger("wi_linkedin.extractor")

_SYSTEM_PROMPT = """You're given a Google search result (title and snippet) for someone's LinkedIn profile page. Read only what the text actually says - never guess or infer a value that isn't clearly present. Extract:
- name: the person's full name, if clearly stated.
- headline: a short description of their current role, e.g. "Software Engineer at Acme Corp" - only if the text actually says this, not inferred from the name or URL alone.
Use null for anything not clearly present in the text."""

_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "linkedin_profile_extraction",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "name": {"type": ["string", "null"]},
                "headline": {"type": ["string", "null"]},
            },
            "required": ["name", "headline"],
            "additionalProperties": False,
        },
    },
}


async def extract_fields(result: SearchResult) -> dict:
    """Returns {"name": str|None, "headline": str|None} - an empty dict
    (both None) on any failure, same "safe default, never a false
    value" principle as this codebase's other narrow classifiers.
    """
    cfg = get_data_access_settings().llm
    client = build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url)
    user_prompt = f"Title: {result.title}\nSnippet: {result.snippet}"
    try:
        raw = await asyncio.to_thread(client.complete, _SYSTEM_PROMPT, user_prompt, 150, _RESPONSE_FORMAT, 0.0)
        parsed = json.loads(raw)
        return {"name": parsed.get("name"), "headline": parsed.get("headline")}
    except Exception:
        logger.error("LinkedIn field extraction failed for link=%r", result.link, exc_info=True)
        return {"name": None, "headline": None}
