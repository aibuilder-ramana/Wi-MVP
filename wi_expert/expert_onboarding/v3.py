"""The expert sign-up's own steps (onboarding v3, the "Wi Expert Onboarding"
canvas; owner 2026-12-16). The person is already a user with a verified
WhatsApp number and has connected Google (which made the expert, signin.py);
then, in order (state._next_action_v3):

    PUT  /api/me/expert/identity      "Nice to meet you, <name>" - name and city, confirmed or edited
    POST /api/me/expert/source/resume a CV (router.py, as before) ... or
    POST /api/me/expert/cv/skip       "Do you have a CV?" - No
    POST /api/me/expert/linkedin/guess
                                      the LinkedIn profile we think is theirs: a link written in the
                                      CV, else one LinkedIn-only search ranked against the CV
                                      (wi-super-root); the expert confirms, picks, pastes or skips
    PUT  /api/me/expert/linkedin      the LinkedIn answer and how the URL came (cv/picked/pasted)
    PUT  /api/me/expert/websites      the expert's own sites (optional)
    POST /api/me/expert/about-you/enrich
                                      THE one search (owner, 2026-12-18): Google, CV, LinkedIn and
                                      websites together, then the evidence-backed About You
    PUT  /api/me/expert/about-you/enriched
                                      edit and approve the generated About You details
    PUT  /api/me/expert/links         the links the expert keeps from what the search found, edits or adds
    POST /api/me/expert/links/search  (older clients) a name-and-city link search; the page no longer calls it
    POST /api/me/expert/ai/profile and /ai/expertises, PATCH /expertises/{id} (router.py): the
                                      expertise, from the CV and the kept links
    POST /api/me/expert/consents      the terms and the privacy notice, at the end
    POST /api/me/expert/complete      verify.py

No prices here: the dashboard asks for prices later.
"""
import logging
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException

from wi_common.db.models import ExpertSource, User
from wi_common.db.session import db_manager
from wi_common.security.service_auth import service_headers
from wi_common.utils.linkedin import normalize_linkedin_url
from wi_connectors.wi_linkedin import lookup_linkedin_profile

from ..auth import CurrentUser
from ..config import get_settings
from . import state
from .router import _expert_of, _out, fail, require_enabled
from .schemas import EnrichedAboutYouIn, ExpertOut, IdentityConfirmIn, LinkedInChoiceIn, LinksIn, WebsitesIn

logger = logging.getLogger("wi_expert.expert_onboarding.v3")

FIND_LINKS_SECONDS = 25.0
GUESS_SECONDS = 30.0
GUESSES_PER_DAY = 3
ENRICH_SECONDS = 70.0
SEARCHES_PER_DAY = 5


def require_v3() -> None:
    if not state.v3_on():
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(prefix="/api/me/expert", tags=["expert-onboarding"],
                   dependencies=[Depends(require_enabled), Depends(require_v3)])


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _with(onboarding: dict[str, Any] | None, **fields: Any) -> dict[str, Any]:
    return {**(onboarding or {}), **fields}


@router.put("/linkedin", response_model=ExpertOut)
async def save_linkedin_choice(body: LinkedInChoiceIn, user: User = CurrentUser) -> ExpertOut:
    """Record the optional LinkedIn answer. Yes never makes the URL mandatory."""
    raw = body.linkedin_url.strip() if body.has_linkedin else ""
    url = normalize_linkedin_url(raw) if raw else None
    if raw and url is None:
        fail(422, "validation", field="linkedin_url", reason="not a LinkedIn profile link")
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        ob = expert.onboarding or {}
        if ob.get("linkedin_answered_at") and (url or "") != ob.get("linkedin_url", ""):
            ob = state.without_search(ob)       # changed after the search: search again
        expert.onboarding = _with(
            ob, has_linkedin=body.has_linkedin, linkedin_url=url or "", linkedin_answered_at=_now(),
            linkedin_source=body.source if url else "",
            # Self-asserted until checked (code on the profile, or LinkedIn sign-in): never shown publicly.
            linkedin_verified=False,
        )
        expert.updated_at = datetime.now(UTC)
        return await _out(session, expert)


async def _guess(payload: dict[str, Any]) -> list[dict[str, str]]:
    url = f"{get_settings().admin.super_root_url.rstrip('/')}/internal/experts/linkedin-guess"
    async with httpx.AsyncClient(timeout=GUESS_SECONDS, headers=service_headers()) as client:
        response = await client.post(url, json=payload)
    response.raise_for_status()
    rows = response.json().get("candidates") or []
    out: list[dict[str, str]] = []
    for row in rows[:3]:
        profile = normalize_linkedin_url(str(row.get("url") or "")) if isinstance(row, dict) else None
        if profile:
            out.append({"url": profile, "name": str(row.get("name") or "")[:120],
                        "headline": str(row.get("headline") or "")[:200],
                        "source": "cv" if row.get("source") == "cv" else "search",
                        "match": "strong" if row.get("match") == "strong" else "possible"})
    return out


@router.post("/linkedin/guess", response_model=ExpertOut)
async def guess_linkedin(user: User = CurrentUser) -> ExpertOut:
    """The LinkedIn profiles we think are this expert's (owner, 2026-12-18): read from the
    CV, else one LinkedIn-only search with the CV's details, ranked against the CV. Real
    search results only - never an invented URL. Nothing found is fine: they paste or skip."""
    async with db_manager.session() as session:
        expert = await _expert_of(session, user)
        ob = expert.onboarding or {}
        today = datetime.now(UTC).date().isoformat()
        if int(ob.get("linkedin_guesses") or 0) >= GUESSES_PER_DAY and ob.get("linkedin_guessed_on") == today:
            fail(429, "search_budget", limit=GUESSES_PER_DAY)
        source = await session.get(ExpertSource, expert.id)
        payload = {
            "name": " ".join(x for x in (expert.first_name, expert.last_name) if x),
            "city": str(ob.get("city") or ""), "country": expert.market,
            "resume_text": (source.text if source and source.kind == "resume" else "")[:8000],
            "user_id": str(user.id),
        }
    try:
        candidates = await _guess(payload)
    except (httpx.HTTPError, ValueError):
        logger.warning("linkedin guess unavailable", extra={"user_id": str(user.id)})
        candidates = []
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        ob = expert.onboarding or {}
        today = datetime.now(UTC).date().isoformat()
        count = int(ob.get("linkedin_guesses") or 0) + 1 if ob.get("linkedin_guessed_on") == today else 1
        expert.onboarding = _with(ob, linkedin_candidates=candidates, linkedin_guessed_at=_now(),
                                  linkedin_guessed_on=today, linkedin_guesses=count)
        expert.updated_at = datetime.now(UTC)
        logger.info("linkedin guessed", extra={"expert_id": str(expert.id), "candidates": len(candidates)})
        return await _out(session, expert)


@router.put("/websites", response_model=ExpertOut)
async def save_websites(body: WebsitesIn, user: User = CurrentUser) -> ExpertOut:
    """The expert's own sites, before the one search (none is fine)."""
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        ob = expert.onboarding or {}
        websites = [link.model_dump() for link in body.links]
        if ob.get("websites_answered_at") and [w["url"] for w in websites] != [w.get("url") for w in ob.get("websites", [])]:
            ob = state.without_search(ob)       # changed after the search: search again
        expert.onboarding = _with(ob, websites=websites, websites_answered_at=_now())
        expert.updated_at = datetime.now(UTC)
        return await _out(session, expert)


@router.put("/identity", response_model=ExpertOut)
async def confirm_identity(body: IdentityConfirmIn, user: User = CurrentUser) -> ExpertOut:
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        expert.first_name = body.first_name
        expert.last_name = body.last_name or None
        expert.onboarding = _with(expert.onboarding, city=body.city, identity_confirmed_at=_now())
        expert.updated_at = datetime.now(UTC)
        return await _out(session, expert)


@router.post("/cv/skip", response_model=ExpertOut)
async def skip_cv(user: User = CurrentUser) -> ExpertOut:
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        expert.onboarding = _with(expert.onboarding, cv_skipped=True)
        expert.updated_at = datetime.now(UTC)
        return await _out(session, expert)


def _fallback_details(name: str, city: str, linkedin_url: str, linkedin: dict[str, Any]) -> dict[str, Any]:
    def joined(rows: Any, fields: tuple[str, ...]) -> list[str]:
        return [", ".join(str(row.get(key) or "").strip() for key in fields if str(row.get(key) or "").strip())
                for row in rows or [] if isinstance(row, dict)]

    return {
        "summary": str(linkedin.get("summary") or "")[:6000],
        "headline": str(linkedin.get("headline") or "")[:200],
        "location": str(linkedin.get("location") or city)[:200],
        "experience": joined(linkedin.get("work_experience"), ("title", "company", "dates"))[:20],
        "education": joined(linkedin.get("education"), ("degree", "school", "dates"))[:20],
        "skills": [str(x)[:500] for x in linkedin.get("skills") or []][:50],
        "certifications": [],
        "public_profiles": ([{"url": linkedin_url, "label": "LinkedIn", "title": name[:120]}]
                            if linkedin_url else []),
    }


async def _linkedin_snapshot(user: User, url: str) -> dict[str, Any]:
    if not url:
        return {}
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        if db_user and db_user.linkedin_url == url and db_user.linkedin_profile:
            return dict(db_user.linkedin_profile)
    try:
        found = await lookup_linkedin_profile(url, user_id=user.id)
    except Exception:  # noqa: BLE001 - enrichment must continue without LinkedIn
        logger.warning("expert enrichment linkedin lookup failed", exc_info=True, extra={"user_id": str(user.id)})
        return {}
    if not found.found:
        return {}
    snapshot = found.model_dump(
        include={"name", "headline", "location", "work_experience", "education", "skills", "summary"}
    )
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        if db_user is not None:
            db_user.set_linkedin(found.linkedin_url, found.source, found.raw_snippet, snapshot)
    return snapshot


async def _enrich(payload: dict[str, Any]) -> dict[str, Any]:
    url = f"{get_settings().admin.super_root_url.rstrip('/')}/internal/experts/enrich"
    async with httpx.AsyncClient(timeout=ENRICH_SECONDS, headers=service_headers()) as client:
        response = await client.post(url, json=payload)
    response.raise_for_status()
    return EnrichedAboutYouIn.model_validate(response.json().get("details") or {}).model_dump()


@router.post("/about-you/enrich", response_model=ExpertOut)
async def enrich_about_you(user: User = CurrentUser) -> ExpertOut:
    """Wait for the existing Exa service, then persist editable structured JSON.

    Provider and parsing failures deliberately save the best local fallback,
    mark the attempt complete, and let the expert continue to review it.
    """
    async with db_manager.session() as session:
        expert = await _expert_of(session, user)
        ob = expert.onboarding or {}
        if not ob.get("linkedin_answered_at"):
            fail(409, "wrong_lifecycle", lifecycle=expert.lifecycle, reason="LinkedIn step not completed")
        source = await session.get(ExpertSource, expert.id)
        name = " ".join(x for x in (expert.first_name, expert.last_name) if x)
        city = str(ob.get("city") or "")
        linkedin_url = str(ob.get("linkedin_url") or "")
        websites = [str(x.get("url")) for x in ob.get("websites") or [] if isinstance(x, dict) and x.get("url")]
        resume_text = source.text if source and source.kind == "resume" else ""
        market = expert.market

    linkedin = await _linkedin_snapshot(user, linkedin_url)
    details = _fallback_details(name, city, linkedin_url, linkedin)
    try:
        details = await _enrich({
            "name": name, "city": city, "country": market, "linkedin_url": linkedin_url,
            "linkedin_data": linkedin, "resume_text": resume_text[:8000], "user_id": str(user.id),
            "websites": websites[:10],
        })
    except (httpx.HTTPError, ValueError):
        logger.warning("expert About You enrichment unavailable; using submitted data",
                       exc_info=True, extra={"user_id": str(user.id)})

    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        now = datetime.now(UTC)
        current = expert.about_you or {}
        expert.about_you = {
            **current, "ideas": current.get("ideas", []), "answer": current.get("answer") or details["summary"],
            "input_mode": current.get("input_mode") or "text", "skipped": False, "details": details,
        }
        # The links screen shows what this one search found, with the expert's own sites first.
        ob = expert.onboarding or {}
        found: list[dict[str, str]] = []
        for link in [*(ob.get("websites") or []), *(details.get("public_profiles") or [])]:
            if isinstance(link, dict) and link.get("url") and all(x["url"] != link["url"] for x in found):
                found.append({"url": str(link["url"]), "label": str(link.get("label") or ""),
                              "title": str(link.get("title") or "")})
        extra = {"links_found": found[:10]} if found and not ob.get("links_found") else {}
        expert.onboarding = _with(expert.onboarding, enrichment_attempted_at=now.isoformat(), **extra)
        expert.updated_at = now
        return await _out(session, expert)


@router.put("/about-you/enriched", response_model=ExpertOut)
async def approve_about_you(body: EnrichedAboutYouIn, user: User = CurrentUser) -> ExpertOut:
    """Save the expert's edits and mark the structured About You JSON approved."""
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        # In the sign-up, after the search; a signed-up expert edits it any time from Edit profile
        # (owner, 2026-12-18: Edit profile has the same fields as the search fills).
        if expert.lifecycle == "onboarding" and not (expert.onboarding or {}).get("enrichment_attempted_at"):
            fail(409, "wrong_lifecycle", lifecycle=expert.lifecycle, reason="About You not enriched yet")
        current = expert.about_you or {}
        details = body.model_dump()
        expert.about_you = {
            **current, "ideas": current.get("ideas", []), "answer": details["summary"], "input_mode": "text",
            "skipped": False, "details": details,
        }
        now = datetime.now(UTC)
        expert.onboarding = _with(expert.onboarding, about_you_reviewed_at=now.isoformat())
        expert.updated_at = now
        return await _out(session, expert)


async def _search(name: str, city: str, country: str, user_id: str) -> list[dict[str, str]]:
    url = f"{get_settings().admin.super_root_url.rstrip('/')}/internal/experts/find-links"
    async with httpx.AsyncClient(timeout=FIND_LINKS_SECONDS, headers=service_headers()) as client:
        response = await client.post(url, json={"name": name, "city": city, "country": country, "user_id": user_id})
    response.raise_for_status()
    found = response.json().get("links") or []
    return [{"url": str(x.get("url", "")), "label": str(x.get("label", "")), "title": str(x.get("title", ""))}
            for x in found if isinstance(x, dict) and x.get("url")]


@router.post("/links/search", response_model=ExpertOut)
async def search_links(user: User = CurrentUser) -> ExpertOut:
    """The expert's public profiles, by their name and city. Found links are
    kept as found (links_found) until the expert reviews them; a search that
    fails finds nothing, and the expert adds links by hand."""
    async with db_manager.session() as session:
        expert = await _expert_of(session, user)
        ob = expert.onboarding or {}
        searches = int(ob.get("link_searches") or 0)
        if searches >= SEARCHES_PER_DAY and ob.get("links_searched_on") == datetime.now(UTC).date().isoformat():
            fail(429, "search_budget", limit=SEARCHES_PER_DAY)
        name = " ".join(p for p in (expert.first_name, expert.last_name) if p)
        city, market = str(ob.get("city") or ""), expert.market
    try:
        found = await _search(name, city, market, str(user.id))
    except (httpx.HTTPError, ValueError):
        logger.warning("expert link search failed")
        found = []
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        today = datetime.now(UTC).date().isoformat()
        ob = expert.onboarding or {}
        count = int(ob.get("link_searches") or 0) + 1 if ob.get("links_searched_on") == today else 1
        expert.onboarding = _with(ob, links_found=found, links_searched_on=today, link_searches=count)
        expert.updated_at = datetime.now(UTC)
        logger.info("expert links found", extra={"expert_id": str(expert.id), "found": len(found)})
        return await _out(session, expert)


@router.put("/links", response_model=ExpertOut)
async def save_links(body: LinksIn, user: User = CurrentUser) -> ExpertOut:
    """The links the expert keeps (none is fine: "carry on without")."""
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        links = [link.model_dump() for link in body.links]
        expert.onboarding = _with(expert.onboarding, links=links, links_reviewed_at=_now())
        expert.updated_at = datetime.now(UTC)
        return await _out(session, expert)


def profile_text(source_text: str | None, onboarding: dict[str, Any] | None) -> str:
    """What the AI reads to write the profile and name the expertise in v3:
    the CV when there is one, and the links the expert kept (titles and sites)."""
    ob = onboarding or {}
    parts = [source_text.strip()] if source_text and source_text.strip() else []
    links = [f"- {x.get('label') or ''}: {x.get('title') or ''} ({x.get('url')})"
             for x in ob.get("links") or [] if isinstance(x, dict) and x.get("url")]
    if links:
        parts.append("Public profiles the expert confirmed:\n" + "\n".join(links))
    if ob.get("city"):
        parts.append(f"City: {ob['city']}")
    return "\n\n".join(parts)
