"""Raw Google Custom Search JSON API call - returns the real ranked
results (title/link/snippet), not an LLM-synthesized answer. Deliberately
separate from wi_answer_query's search_the_web tool: that one asks an
LLM a question and gets prose back with no guaranteed result list behind
it; this needs the literal first search result itself.
"""
import logging
from typing import List

import httpx
from pydantic import BaseModel

from .config import get_linkedin_settings

logger = logging.getLogger("wi_linkedin.search")

_ENDPOINT = "https://www.googleapis.com/customsearch/v1"


class SearchResult(BaseModel):
    title: str
    link: str
    snippet: str


async def google_search(query: str, num_results: int = 1) -> List[SearchResult]:
    """Returns up to `num_results` ranked results, or an empty list if the
    CSE isn't configured or the request fails - callers treat "no
    results" the same way whether it's because nothing matched or
    because the search itself couldn't run, since there's nothing more
    specific a caller could do with either case today.
    """
    settings = get_linkedin_settings()
    if not settings.google_cse_api_key or not settings.google_cse_engine_id:
        logger.warning("Google CSE not configured - GOOGLE_CSE_API_KEY/GOOGLE_CSE_ENGINE_ID missing")
        return []

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(_ENDPOINT, params={
                "key": settings.google_cse_api_key,
                "cx": settings.google_cse_engine_id,
                "q": query,
                "num": num_results,
            })
        response.raise_for_status()
    except httpx.HTTPError:
        logger.error("Google CSE request failed for query=%r", query, exc_info=True)
        return []

    items = response.json().get("items", [])
    return [
        SearchResult(title=item.get("title", ""), link=item.get("link", ""), snippet=item.get("snippet", ""))
        for item in items
    ]
