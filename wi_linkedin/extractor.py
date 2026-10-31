"""V2's extraction step: a narrow, structured LLM call that reads
whatever search.py's broad research text actually says - never a regex
against free-form LLM prose, which varies in shape every call (same "no
regex extraction" rule this codebase already follows elsewhere for
field extraction). Deliberately a second, separate call from the broad
search itself - confirmed live (2026-11-01) that asking the
search-grounded model directly for a named section like "employment
history" can make it refuse, even when a broad "tell me everything"
prompt moments earlier surfaced the same underlying information. This
step never touches search or LinkedIn again, so it isn't subject to
that refusal behavior - it's pure text-to-structured-JSON parsing.
"""
import asyncio
import json
import logging

from llm_gateway.clients import build_client
from wi_data_access.config import get_settings as get_data_access_settings

logger = logging.getLogger("wi_linkedin.extractor")

_SYSTEM_PROMPT = """You're given research text about a person, gathered from a web search of their LinkedIn profile. Read only what the text actually says - never guess or infer a value that isn't clearly present. Extract:
- name: full name, if clearly stated.
- headline: a short description of their current role, e.g. "Software Engineer at Acme Corp".
- location: their stated location, if present.
- work_experience: a list of {company, title, dates} for each job clearly mentioned - leave title/dates null if not stated for that entry, but still include the company.
- education: a list of {school, degree, dates} for each school clearly mentioned.
- skills: a list of skill/technology names clearly mentioned.
- summary: a short (1-3 sentence) summary of their background, in your own words, based only on what's in the text.
Use null (or an empty list) for anything not clearly present in the text."""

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
                "location": {"type": ["string", "null"]},
                "work_experience": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "company": {"type": ["string", "null"]},
                            "title": {"type": ["string", "null"]},
                            "dates": {"type": ["string", "null"]},
                        },
                        "required": ["company", "title", "dates"],
                        "additionalProperties": False,
                    },
                },
                "education": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "school": {"type": ["string", "null"]},
                            "degree": {"type": ["string", "null"]},
                            "dates": {"type": ["string", "null"]},
                        },
                        "required": ["school", "degree", "dates"],
                        "additionalProperties": False,
                    },
                },
                "skills": {"type": "array", "items": {"type": "string"}},
                "summary": {"type": ["string", "null"]},
            },
            "required": ["name", "headline", "location", "work_experience", "education", "skills", "summary"],
            "additionalProperties": False,
        },
    },
}

_EMPTY_RESULT = {
    "name": None, "headline": None, "location": None,
    "work_experience": [], "education": [], "skills": [], "summary": None,
}


async def extract_fields(broad_text: str) -> dict:
    """Returns the fields above, or _EMPTY_RESULT on any failure - same
    "safe default, never a false value" principle as this codebase's
    other narrow classifiers.
    """
    if not broad_text.strip():
        return dict(_EMPTY_RESULT)
    cfg = get_data_access_settings().llm
    client = build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url)
    try:
        raw = await asyncio.to_thread(client.complete, _SYSTEM_PROMPT, broad_text, 500, _RESPONSE_FORMAT, 0.0)
        parsed = json.loads(raw)
        return {
            "name": parsed.get("name"),
            "headline": parsed.get("headline"),
            "location": parsed.get("location"),
            "work_experience": parsed.get("work_experience") or [],
            "education": parsed.get("education") or [],
            "skills": parsed.get("skills") or [],
            "summary": parsed.get("summary"),
        }
    except Exception:
        logger.error("LinkedIn field extraction failed", exc_info=True)
        return dict(_EMPTY_RESULT)
