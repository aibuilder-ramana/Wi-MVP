"""The one stable entrypoint callers (an agent tool, a website route)
use: lookup_linkedin_profile(url) -> LinkedInProfile. This signature and
schemas.LinkedInProfile's shape are the contract - a later version
replacing how extraction actually works only ever changes what happens
inside this function's body, never what it takes or returns.

V2 (2026-11-01, replaced V1's Google Custom Search - that API closed to
new customers): a broad web search via a search-grounded LLM
(search.py), then a narrow structured-extraction pass over that text
(extractor.py). See both modules' docstrings for why it's split into
two calls rather than one.
"""
import uuid

from .extractor import extract_fields
from .schemas import EducationEntry, LinkedInProfile, WorkExperienceEntry
from .search import broad_search

_SOURCE_V2 = "llm_search_v2"

# Raw research text is capped before storage - transparency/debugging
# only, not meant to be a full transcript.
_RAW_SNIPPET_MAX_CHARS = 2000


async def lookup_linkedin_profile(linkedin_url: str, *, user_id: uuid.UUID) -> LinkedInProfile:
    """user_id: who asked for the lookup - its LLM calls are attributed to them."""
    raw_text = await broad_search(linkedin_url, user_id=user_id)
    if not raw_text:
        return LinkedInProfile(linkedin_url=linkedin_url, found=False, source=_SOURCE_V2)

    fields = await extract_fields(raw_text, user_id=user_id)
    return LinkedInProfile(
        linkedin_url=linkedin_url,
        found=True,
        source=_SOURCE_V2,
        name=fields["name"],
        headline=fields["headline"],
        location=fields["location"],
        work_experience=[WorkExperienceEntry(**entry) for entry in fields["work_experience"]],
        education=[EducationEntry(**entry) for entry in fields["education"]],
        skills=fields["skills"],
        summary=fields["summary"],
        raw_snippet=raw_text[:_RAW_SNIPPET_MAX_CHARS],
    )
