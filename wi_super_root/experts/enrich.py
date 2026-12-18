"""Evidence-backed About You enrichment for expert onboarding.

The existing Exa client finds public evidence about the person. The fast
model then merges that evidence with the Google identity, an optional
LinkedIn snapshot and optional extracted resume text. The model is required
to leave unsupported fields empty; a provider failure falls back to the
submitted evidence so onboarding can continue.
"""
import json
import logging
import uuid
from typing import Any

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_super_root.agent.answers.write import exa
from wi_super_root.agent.llm import fast_client
from wi_super_root.config import get_settings
from wi_super_root.experts import linkedin_guess

logger = logging.getLogger("wi_super_root.experts.enrich")

_SYSTEM = """You write the About You for an expert joining Wi, where people get advice from vetted experts.
The expert checks and edits it, then it shows on their public page, so every fact must be right.

You get: their name and city, their CV text, LinkedIn data, their own websites, and numbered web
results from one search.

1. Decide which web results are about THIS person: the same name AND at least one detail that matches
   the CV or LinkedIn (employer, role, field, city, college). Drop results about someone else with the
   same name, and pages that only mention them in passing.
2. Fill the fields from the CV, LinkedIn, their websites and the results you kept. Nothing else.
   - headline: their role and where, e.g. "Paediatrician · Manipal Hospital, Bengaluru". Under 80 characters.
   - summary: 3 to 5 plain sentences in the first person ("I am a paediatrician..."): what they do, for
     whom, how long (only if stated), and notable work. No praise words like "passionate" or "world-class".
   - location: "City, Country".
   - experience: one line each, "Role, Organisation (years)", newest first.
   - education: one line each, "Degree, Institution (year)".
   - skills: up to 15 specific skills of their field (not "communication" or "teamwork").
   - certifications: licences, registrations and board certifications, with the issuer.
   - public_profiles: pages about this person only - their own websites first, then LinkedIn, then the
     results you kept. label: the site in a word or two ("Practo", "Personal site", "Google Scholar");
     title: the page title.
Rules: never guess or infer employers, dates, degrees, skills or achievements; leave a field empty when
nothing supports it. The CV and LinkedIn win when a web page disagrees. Never include phone numbers,
email addresses or home addresses. Return only the JSON object."""

_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {"name": "expert_about_you", "strict": True, "schema": {
        "type": "object", "additionalProperties": False,
        "required": ["summary", "headline", "location", "experience", "education", "skills",
                     "certifications", "public_profiles"],
        "properties": {
            "summary": {"type": "string"},
            "headline": {"type": "string"},
            "location": {"type": "string"},
            "experience": {"type": "array", "items": {"type": "string"}},
            "education": {"type": "array", "items": {"type": "string"}},
            "skills": {"type": "array", "items": {"type": "string"}},
            "certifications": {"type": "array", "items": {"type": "string"}},
            "public_profiles": {"type": "array", "items": {
                "type": "object", "additionalProperties": False,
                "required": ["url", "label", "title"],
                "properties": {"url": {"type": "string"}, "label": {"type": "string"},
                               "title": {"type": "string"}},
            }},
        },
    }},
}


def _strings(values: Any, limit: int) -> list[str]:
    return [str(v).strip()[:500] for v in values or [] if str(v).strip()][:limit]


def _fallback(name: str, city: str, linkedin_url: str, linkedin: dict[str, Any],
              public: list[exa.ExaResult]) -> dict[str, Any]:
    jobs = [", ".join(str(job.get(k) or "").strip() for k in ("title", "company", "dates")
                      if str(job.get(k) or "").strip()) for job in linkedin.get("work_experience") or []]
    schools = [", ".join(str(row.get(k) or "").strip() for k in ("degree", "school", "dates")
                         if str(row.get(k) or "").strip()) for row in linkedin.get("education") or []]
    profiles = ([{"url": linkedin_url, "label": "LinkedIn", "title": str(linkedin.get("headline") or name)[:120]}]
                if linkedin_url else [])
    for result in public:
        if result.url not in {p["url"] for p in profiles}:
            profiles.append({"url": result.url, "label": "Public profile", "title": result.title[:120]})
    return {
        "summary": str(linkedin.get("summary") or "").strip()[:6000],
        "headline": str(linkedin.get("headline") or "").strip()[:200],
        "location": str(linkedin.get("location") or city).strip()[:200],
        "experience": _strings(jobs, 20),
        "education": _strings(schools, 20),
        "skills": _strings(linkedin.get("skills"), 50),
        "certifications": [],
        "public_profiles": profiles[:10],
    }


async def _cv_facts(resume_text: str, usage: LLMUsage) -> dict[str, Any]:
    """Title and employer from the CV: the LinkedIn guess's fast reading."""
    return await linkedin_guess.read_cv(resume_text, usage)


async def search_query(name: str, city: str, linkedin: dict[str, Any], resume_text: str, usage: LLMUsage) -> str:
    """The one search, in words (owner, 2026-12-18: "a proper prompt, what we are expecting"):
    who the person is - role and employer from LinkedIn, else read from the CV - and the pages
    we want about them. Exa reads a description better than a list of keywords."""
    role = str(linkedin.get("headline") or "").strip()
    jobs = linkedin.get("work_experience") or []
    employer = str(jobs[0].get("company") or "").strip() if jobs and isinstance(jobs[0], dict) else ""
    if not (role and employer) and resume_text.strip():
        cv = await _cv_facts(resume_text, usage)
        role = role or str(cv.get("title") or "").strip()
        employer = employer or str(cv.get("employer") or "").strip()
    who = name.strip()
    if role:
        who += f", {role}"
    if employer and employer.casefold() not in who.casefold():
        who += f" at {employer}"
    if city.strip():
        who += f" in {city.strip()}"
    return (f"Pages about {who}: their own website or practice page, their profile on an employer, hospital, "
            "university or firm site, professional directory listings, articles or papers they wrote, talks, "
            "interviews, news and awards.")


async def enrich(  # noqa: PLR0913 - mirrors the bounded internal request fields
    *, name: str, city: str, country: str | None, linkedin_url: str,
    linkedin: dict[str, Any], resume_text: str, user_id: uuid.UUID, websites: list[str] | None = None,
) -> dict[str, Any]:
    """Return structured professional facts; never fail the onboarding flow."""
    query = await search_query(name, city, linkedin, resume_text, LLMUsage(Feature.EXPERT_ONBOARDING, user_id))
    public: list[exa.ExaResult] = []
    if name.strip():
        try:
            public = await exa.search(
                query, api_key=get_settings().agent.exa_api_key, num_results=8,
                usage=LLMUsage(Feature.EXPERT_ONBOARDING, user_id), country=country,
            )
        except exa.ExaUnavailable:
            logger.warning("expert enrichment search unavailable", extra={"user_id": str(user_id)})

    fallback = _fallback(name, city, linkedin_url, linkedin, public)
    own = [u for u in websites or [] if u.startswith(("https://", "http://"))]
    for url in reversed(own):          # the expert's own sites come first in the links they review
        if all(p["url"] != url for p in fallback["public_profiles"]):
            fallback["public_profiles"].insert(0, {"url": url, "label": "Website", "title": ""})
    evidence = "\n\n".join(
        f"[{i}] {item.title}\nURL: {item.url}\n{item.passages}" for i, item in enumerate(public, start=1)
    )
    prompt = json.dumps({
        "google_identity": {"name": name, "city": city, "country": country or ""},
        "linkedin_url": linkedin_url,
        "own_websites": own,
        "linkedin_data": linkedin,
        "resume_text": resume_text[:8000],
        "public_web_evidence": evidence[:16000],
    }, ensure_ascii=False)
    try:
        raw = await acomplete(
            fast_client(LLMUsage(Feature.EXPERT_ONBOARDING, user_id)), _SYSTEM, prompt, 1800, _FORMAT, 0.0,
        )
        data = json.loads(raw)
        return {
            "summary": str(data.get("summary") or "")[:6000],
            "headline": str(data.get("headline") or "")[:200],
            "location": str(data.get("location") or "")[:200],
            "experience": _strings(data.get("experience"), 20),
            "education": _strings(data.get("education"), 20),
            "skills": _strings(data.get("skills"), 50),
            "certifications": _strings(data.get("certifications"), 20),
            "public_profiles": [p for p in data.get("public_profiles") or [] if isinstance(p, dict)][:10],
        }
    except Exception:  # noqa: BLE001 - enrichment is explicitly non-blocking
        logger.warning("expert enrichment synthesis unavailable", exc_info=True, extra={"user_id": str(user_id)})
        return fallback
