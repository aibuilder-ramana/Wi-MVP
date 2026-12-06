"""The stable public contract every extraction method must return.

This is what "separate section, no change to input/output" (the whole
point of this package) actually means in code: service.py's signature
and this shape are what callers (an agent tool, a website endpoint)
depend on. V2's extraction method (search.py + extractor.py) replaced
V1's Google-Custom-Search-snippet approach wholesale by changing only
what's inside those two files - this file only grew new fields (richer
data the new method can actually surface), it never had to change shape.
"""

from pydantic import BaseModel, Field


class LinkedInLookupUnavailable(Exception):  # noqa: N818 - reads as a state, like TimeoutError
    """No provider could answer in time (down, out of credits, or too
    slow). Not the same as "this profile doesn't exist", which is a
    LinkedInProfile with found=False: this one is worth retrying."""


class WorkExperienceEntry(BaseModel):
    company: str | None = None
    title: str | None = None
    dates: str | None = None


class EducationEntry(BaseModel):
    school: str | None = None
    degree: str | None = None
    dates: str | None = None


class LinkedInProfile(BaseModel):
    linkedin_url: str
    found: bool = Field(
        description="False if the broad search returned nothing usable at all - "
        "distinct from `found=True` with every field still empty, which means "
        "a result existed but nothing could be confidently read from it."
    )
    name: str | None = None
    headline: str | None = None
    location: str | None = None
    work_experience: list[WorkExperienceEntry] = Field(default_factory=list)
    education: list[EducationEntry] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    summary: str | None = None
    # Which method produced this: "llm_search_v2" (V2), "datamagnet",
    # "reverse_contact" or "reverse_contact_live" (V3), "mock" (local); was
    # "google_search_v1". Lets a caller tell methods apart without a
    # schema change if a later version replaces this one too.
    source: str
    # V2 only: the broad search's raw text, capped, kept for transparency/
    # debugging. V3 leaves it empty (None): the providers return structured
    # data, and nothing reads this column.
    raw_snippet: str | None = None
