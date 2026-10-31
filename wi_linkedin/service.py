"""The one stable entrypoint callers (an agent tool, a website route)
use: lookup_linkedin_profile(url) -> LinkedInProfile. This signature and
schemas.LinkedInProfile's shape are the contract - a later version
replacing how extraction actually works (a real scraping provider,
LinkedIn's own OAuth for the account owner's own profile) only ever
changes what happens inside this function's body, never what it takes
or returns.

V1: a plain Google search for the URL, first result, whatever a narrow
LLM call can read out of its title+snippet. Crude on purpose - see the
module docstrings on search.py/extractor.py for why each piece is built
the way it is.
"""
from .extractor import extract_fields
from .schemas import LinkedInProfile
from .search import google_search

_SOURCE_V1 = "google_search_v1"


async def lookup_linkedin_profile(linkedin_url: str) -> LinkedInProfile:
    results = await google_search(f"linkedin {linkedin_url}", num_results=1)
    if not results:
        return LinkedInProfile(linkedin_url=linkedin_url, found=False, source=_SOURCE_V1)

    first = results[0]
    fields = await extract_fields(first)
    return LinkedInProfile(
        linkedin_url=linkedin_url,
        found=True,
        name=fields.get("name"),
        headline=fields.get("headline"),
        source=_SOURCE_V1,
        raw_snippet=first.snippet,
    )
