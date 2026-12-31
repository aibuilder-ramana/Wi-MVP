"""Exa web search (https://exa.ai): one POST /search per query, results
with a short text excerpt and the passages most relevant to the query.

Exa matches on meaning, so a query written like the post we hope to find
("we did our bachelor trip in Goa in December, here's what worked")
returns people's own write-ups rather than SEO listicles.

Each call's price, as Exa reports it in costDollars, is added to the daily
budget (llm_gateway.budget.record_service_cost), and no call is made once
the budget is spent. Only the search text and a country code are sent;
nothing that identifies the user.
"""
import asyncio
import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from llm_gateway.budget import ensure_within_budget, record_service_cost
from llm_gateway.usage import LLMUsage

logger = logging.getLogger("wi_super_root.agent.exa")

EXA_SEARCH_URL = "https://api.exa.ai/search"
_TEXT_CHARS = 1500       # page excerpt per result
_PASSAGE_CHARS = 2500    # cap on the relevant passages kept per result


@dataclass(frozen=True)
class ExaResult:
    url: str
    title: str
    published: str | None   # YYYY-MM-DD, when Exa knows it
    passages: str           # the most relevant passages, or the start of the page


class ExaUnavailable(RuntimeError):
    """No key configured, the budget is spent, or Exa failed."""


def _passages(item: dict[str, Any]) -> str:
    highlights = [h.strip() for h in item.get("highlights") or [] if isinstance(h, str) and h.strip()]
    text = "\n...\n".join(highlights) or (item.get("text") or "").strip()
    return text[:_PASSAGE_CHARS]


def _is_exa_page(url: str) -> bool:
    """Exa's own pages (e.g. exa.ai/library/places?...) are search
    artefacts, not sources a user can read."""
    host = url.split("/")[2].lower() if url.count("/") >= 2 else ""
    return host == "exa.ai" or host.endswith(".exa.ai")


def parse_results(payload: dict[str, Any]) -> list[ExaResult]:
    results = []
    for item in payload.get("results") or []:
        url = (item.get("url") or "").strip()
        passages = _passages(item)
        if not url.startswith(("http://", "https://")) or not passages or _is_exa_page(url):
            continue
        published = (item.get("publishedDate") or "")[:10] or None
        results.append(ExaResult(url=url, title=(item.get("title") or "").strip(), published=published, passages=passages))
    return results


async def search(  # noqa: PLR0913 - keyword-only options
    query: str, *, api_key: str, num_results: int, usage: LLMUsage, country: str | None = None,
    timeout: float = 20.0, client: httpx.AsyncClient | None = None, include_domains: list[str] | None = None,
) -> list[ExaResult]:
    """include_domains limits the search to those sites (e.g. youtube.com
    for videos)."""
    if not api_key:
        raise ExaUnavailable("EXA_API_KEY is not set")
    await asyncio.to_thread(ensure_within_budget)   # Postgres: off the event loop
    body: dict[str, Any] = {
        "query": query,
        "type": "auto",
        "numResults": num_results,
        "contents": {"text": {"maxCharacters": _TEXT_CHARS}, "highlights": {"numSentences": 3, "query": query}},
    }
    if country and len(country) == 2 and country.isalpha():
        body["userLocation"] = country.upper()
    if include_domains:
        body["includeDomains"] = include_domains
    headers = {"x-api-key": api_key, "Content-Type": "application/json"}
    try:
        if client is not None:
            response = await client.post(EXA_SEARCH_URL, json=body, headers=headers, timeout=timeout)
        else:
            async with httpx.AsyncClient() as own:
                response = await own.post(EXA_SEARCH_URL, json=body, headers=headers, timeout=timeout)
        response.raise_for_status()
        payload = response.json(parse_float=Decimal)
    except (httpx.HTTPError, ValueError) as exc:
        # The status code only: the response body could echo the query.
        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        logger.warning("Exa search failed", extra={"status": status, "error": type(exc).__name__})
        raise ExaUnavailable("Exa search failed") from exc
    cost = (payload.get("costDollars") or {}).get("total")
    if isinstance(cost, (int, float, Decimal)):
        await asyncio.to_thread(record_service_cost, "exa-search", cost, usage=usage)
    return parse_results(payload)
