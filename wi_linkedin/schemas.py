"""The stable public contract every extraction method must return.

This is what "separate section, no change to input/output" (the whole
point of this package) actually means in code: service.py's signature
and this shape are what callers (an agent tool, a website endpoint)
depend on. V2's extraction method (search.py + extractor.py) replaced
V1's Google-Custom-Search-snippet approach wholesale by changing only
what's inside those two files - this file only grew new fields (richer
data the new method can actually surface), it never had to change shape.
"""
from typing import List, Optional

from pydantic import BaseModel, Field


class WorkExperienceEntry(BaseModel):
    company: Optional[str] = None
    title: Optional[str] = None
    dates: Optional[str] = None


class EducationEntry(BaseModel):
    school: Optional[str] = None
    degree: Optional[str] = None
    dates: Optional[str] = None


class LinkedInProfile(BaseModel):
    linkedin_url: str
    found: bool = Field(
        description="False if the broad search returned nothing usable at all - "
        "distinct from `found=True` with every field still empty, which means "
        "a result existed but nothing could be confidently read from it."
    )
    name: Optional[str] = None
    headline: Optional[str] = None
    location: Optional[str] = None
    work_experience: List[WorkExperienceEntry] = Field(default_factory=list)
    education: List[EducationEntry] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    summary: Optional[str] = None
    # Which extraction method produced this - "llm_search_v2" today (was
    # "google_search_v1"). Lets a caller tell methods apart without a
    # schema change if a later version replaces this one too.
    source: str
    # The broad search's raw text, capped, kept for transparency/
    # debugging and so a later version can re-extract from already-
    # fetched text without a new search.
    raw_snippet: Optional[str] = None
