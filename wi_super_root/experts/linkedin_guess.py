"""Which LinkedIn profile is this expert's (owner, 2026-12-18), for the sign-up's
"Is this your LinkedIn?" step (wi-expert asks, /internal/experts/linkedin-guess).

Never an invented URL: every candidate is a link written in the CV or a real
search result, and the expert confirms it.

    1. Read the CV (one fast structured call): a LinkedIn link written in it, the
       current title and employer. A link in the CV is the answer - no search.
    2. Otherwise one Exa search, limited to linkedin.com, for the name, title,
       employer and city.
    3. Rank the results against what we know (one fast structured call): the name
       must match (initials and spelling allowed), then employer, title, city,
       college. Only "strong" and "possible" matches come back, best first, at most 3.

Any failure finds nothing: the expert pastes their link or carries on without.
"""
import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_common.utils.linkedin import normalize_linkedin_url
from wi_super_root.agent.answers.write import exa
from wi_super_root.agent.llm import fast_client
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.experts.linkedin_guess")

MAX_CANDIDATES = 3
SEARCH_RESULTS = 6

_READ_SYSTEM = """You read one person's CV. Copy facts exactly as written; never infer.
linkedin_url: a linkedin.com profile address written in the CV, else "".
title: their current job title, else "". employer: their current employer, else "".
colleges: up to 3 colleges or universities named in the CV."""

_READ_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {"name": "cv_linkedin_facts", "strict": True, "schema": {
        "type": "object", "additionalProperties": False,
        "required": ["linkedin_url", "title", "employer", "colleges"],
        "properties": {"linkedin_url": {"type": "string"}, "title": {"type": "string"},
                       "employer": {"type": "string"},
                       "colleges": {"type": "array", "items": {"type": "string"}}},
    }},
}

_RANK_SYSTEM = """You decide which LinkedIn profiles belong to one person.
The person's name must match the profile's name (initials, titles like Dr, and small spelling
differences allowed). Then employer, job title, city and college raise confidence.
strong: the name matches and at least one of employer, title or college matches.
possible: the name matches but nothing else can be checked.
no: the name does not match, or the profile is clearly someone else.
Judge only from the text given."""

_RANK_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {"name": "linkedin_matches", "strict": True, "schema": {
        "type": "object", "additionalProperties": False, "required": ["matches"],
        "properties": {"matches": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["index", "match", "name", "headline"],
            "properties": {"index": {"type": "integer"},
                           "match": {"type": "string", "enum": ["strong", "possible", "no"]},
                           "name": {"type": "string"}, "headline": {"type": "string"}},
        }}},
    }},
}


def profile_url(raw: str) -> str | None:
    """A personal LinkedIn profile (linkedin.com/in/...), normalised; company pages, posts
    and jobs are not someone's profile."""
    url = normalize_linkedin_url(raw)
    return url if url and "linkedin.com/in/" in url.lower() else None


@dataclass(frozen=True)
class Candidate:
    url: str
    name: str
    headline: str
    source: str     # "cv" | "search"
    match: str      # "strong" | "possible"

    def as_dict(self) -> dict[str, str]:
        return {"url": self.url, "name": self.name, "headline": self.headline,
                "source": self.source, "match": self.match}


async def read_cv(resume_text: str, usage: LLMUsage) -> dict[str, Any]:
    """Title, employer, colleges and a LinkedIn link from the CV (also shapes the one search)."""
    if not resume_text.strip():
        return {}
    try:
        raw = await acomplete(fast_client(usage), _READ_SYSTEM, resume_text[:8000], 300, _READ_FORMAT, 0.0)
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 - a guess never blocks the sign-up
        logger.warning("cv read for linkedin unavailable", exc_info=True)
        return {}


async def _rank(person: dict[str, Any], results: list[exa.ExaResult], usage: LLMUsage) -> list[Candidate]:
    listing = "\n\n".join(f"[{i}] {r.title}\nURL: {r.url}\n{r.passages[:500]}" for i, r in enumerate(results))
    prompt = json.dumps({"person": person, "profiles": listing}, ensure_ascii=False)
    try:
        raw = await acomplete(fast_client(usage), _RANK_SYSTEM, prompt, 600, _RANK_FORMAT, 0.0)
        rows = json.loads(raw).get("matches") or []
    except Exception:  # noqa: BLE001 - a guess never blocks the sign-up
        logger.warning("linkedin ranking unavailable", exc_info=True)
        return []
    order = {"strong": 0, "possible": 1}
    picked: list[Candidate] = []
    for row in sorted((r for r in rows if isinstance(r, dict) and r.get("match") in order),
                      key=lambda r: order[r["match"]]):
        index = row.get("index")
        if not isinstance(index, int) or not 0 <= index < len(results):
            continue
        url = profile_url(results[index].url)
        if url and all(c.url != url for c in picked):
            picked.append(Candidate(url=url, name=str(row.get("name") or "")[:120],
                                    headline=str(row.get("headline") or "")[:200],
                                    source="search", match=str(row["match"])))
    return picked[:MAX_CANDIDATES]


async def guess(*, name: str, city: str, country: str | None, resume_text: str,
                user_id: uuid.UUID) -> list[Candidate]:
    usage = LLMUsage(Feature.EXPERT_ONBOARDING, user_id)
    facts = await read_cv(resume_text, usage)
    written = profile_url(str(facts.get("linkedin_url") or ""))
    if written:
        headline = " · ".join(x for x in (str(facts.get("title") or ""), str(facts.get("employer") or "")) if x)
        return [Candidate(url=written, name=name, headline=headline, source="cv", match="strong")]
    if not name.strip():
        return []
    query = " ".join(x for x in (name, str(facts.get("title") or ""), str(facts.get("employer") or ""), city)
                     if x.strip())
    try:
        results = await exa.search(query, api_key=get_settings().agent.exa_api_key, num_results=SEARCH_RESULTS,
                                   usage=usage, country=country, include_domains=["linkedin.com"])
    except exa.ExaUnavailable:
        logger.warning("linkedin guess search unavailable", extra={"user_id": str(user_id)})
        return []
    profiles = [r for r in results if profile_url(r.url)]
    if not profiles:
        return []
    person = {"name": name, "city": city, "title": facts.get("title") or "", "employer": facts.get("employer") or "",
              "colleges": facts.get("colleges") or [], "cv_excerpt": resume_text[:1500]}
    return await _rank(person, profiles, usage)
