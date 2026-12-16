"""The expert sign-up's own steps (onboarding v3, the "Wi Expert Onboarding"
canvas; owner 2026-12-16). The person is already a user with a verified
WhatsApp number and has connected Google (which made the expert, signin.py);
then, in order (state._next_action_v3):

    PUT  /api/me/expert/identity      "Nice to meet you, <name>" - name and city, confirmed or edited
    POST /api/me/expert/source/resume a CV (router.py, as before) ... or
    POST /api/me/expert/cv/skip       "Do you have a CV?" - No
    POST /api/me/expert/links/search  "Looking for your public profiles..." - an Exa search for the
                                      expert's name and city, by wi-super-root; results kept as found
    PUT  /api/me/expert/links         the links the expert keeps, edits or adds ("Continue")
    POST /api/me/expert/ai/profile and /ai/expertises, PATCH /expertises/{id} (router.py): the
                                      expertise, from the CV and the kept links
    POST /api/me/expert/consents      the terms and the privacy notice, at the end
    POST /api/me/expert/complete      verify.py

No about-you and no prices here: the dashboard asks for prices later.
"""
import logging
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException

from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_common.security.service_auth import service_headers

from ..auth import CurrentUser
from ..config import get_settings
from . import state
from .router import _expert_of, _out, fail, require_enabled
from .schemas import ExpertOut, IdentityConfirmIn, LinksIn

logger = logging.getLogger("wi_expert.expert_onboarding.v3")

FIND_LINKS_SECONDS = 25.0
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
