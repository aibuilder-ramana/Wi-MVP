"""Broad, open-ended web search via the same search-grounded LLM path
wi_rag.answer's search_the_web/answer_from_general_knowledge already
uses - OpenAI's own sanctioned search-grounded model doing the actual
fetching server-side, not anything built here. No new API/credential:
reuses the shared provider/key wi_common.config already configures,
just a different model name (LinkedInConfig.search_model).

Deliberately open-ended rather than targeted at one section (e.g. "list
their work experience") - confirmed live (2026-11-01) that naming a
specific section like "employment history" makes the model treat it as
private-data extraction and refuse, even for the exact same person/URL
that a broad "tell me everything publicly available" prompt answers
fully. extractor.py's narrow extraction pass is what pulls structured
fields back out afterward, never this step.
"""
import asyncio
import logging
import uuid

from llm_gateway.clients import build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings

from .config import get_linkedin_settings

logger = logging.getLogger("wi_connectors.wi_linkedin.search")

_SYSTEM_PROMPT = (
    "You are a careful research assistant. Report everything you actually find - "
    "be thorough, but never guess or fabricate a detail that is not really there."
)


def _broad_search_prompt(linkedin_url: str) -> str:
    return (
        "Search the web for this person's LinkedIn profile and tell me everything "
        "publicly available about them - their background, work experience "
        "(companies, titles, dates if available), education, certifications, "
        f"skills, projects, and anything else listed. URL: {linkedin_url}"
    )


async def broad_search(linkedin_url: str, *, user_id: uuid.UUID) -> str:
    """Returns the raw research text, or "" on any failure - same "safe
    default, never raise" convention as this codebase's other narrow/
    external calls. Not narrow or structured by design; extractor.py
    does that from this text afterward.
    """
    settings = get_linkedin_settings()
    cfg = get_data_access_settings().llm
    client = build_client(
        cfg.provider, settings.search_model, cfg.api_key, cfg.base_url, usage=LLMUsage(Feature.LINKEDIN_SEARCH, user_id),
    )
    try:
        return (await asyncio.to_thread(
            client.complete, _SYSTEM_PROMPT, _broad_search_prompt(linkedin_url), 600,
        )) or ""
    except Exception:
        logger.error("LinkedIn broad search failed for url=%r", linkedin_url, exc_info=True)
        return ""
