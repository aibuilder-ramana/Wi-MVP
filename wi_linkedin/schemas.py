"""The stable public contract every extraction method must return.

This is what "separate section, no change to input/output" (the whole
point of this package) actually means in code: service.py's signature
and this shape are what callers (an agent tool, a website endpoint)
depend on. V1's extraction method (search.py + extractor.py) can be
replaced wholesale by a V2 (a real scraping provider, LinkedIn's own
OAuth for the account owner's own profile, etc.) by changing only what's
inside LinkedInLookup.run() - never this file, never service.py's
function signature.
"""
from typing import Optional

from pydantic import BaseModel, Field


class LinkedInProfile(BaseModel):
    linkedin_url: str
    found: bool = Field(
        description="False if no search result was found for this URL at all - "
        "distinct from `found=True` with every field still null, which means "
        "a result existed but nothing could be confidently read from it."
    )
    name: Optional[str] = None
    headline: Optional[str] = None
    # Which extraction method produced this - "google_search_v1" today.
    # Lets a caller (or a later migration) tell V1 results apart from a
    # future, richer method without needing a schema change.
    source: str
    # The raw search snippet this was read from, kept for transparency/
    # debugging and so a later version can re-extract from already-
    # fetched text without a new search.
    raw_snippet: Optional[str] = None
