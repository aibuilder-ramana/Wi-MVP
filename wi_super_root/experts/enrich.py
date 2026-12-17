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

logger = logging.getLogger("wi_super_root.experts.enrich")

_SYSTEM = """You build a factual professional About You record for one person.
Use only the supplied Google identity, LinkedIn data, resume text, and numbered public web evidence.
Do not infer employers, dates, qualifications, skills, or achievements. Omit anything unsupported.
Prefer the person's resume and LinkedIn data when public pages conflict. Deduplicate repeated facts.
The summary is a concise first-person-ready professional overview, but never invents claims.
Return only the required JSON object."""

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


async def enrich(  # noqa: PLR0913 - mirrors the bounded internal request fields
    *, name: str, city: str, country: str | None, linkedin_url: str,
    linkedin: dict[str, Any], resume_text: str, user_id: uuid.UUID, websites: list[str] | None = None,
) -> dict[str, Any]:
    """Return structured professional facts; never fail the onboarding flow."""
    clues = [name.strip(), city.strip(), str(linkedin.get("headline") or "").strip()]
    jobs = linkedin.get("work_experience") or []
    if jobs and isinstance(jobs[0], dict):
        clues.append(str(jobs[0].get("company") or "").strip())
    query = " ".join(x for x in clues if x) + " professional profile experience"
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
