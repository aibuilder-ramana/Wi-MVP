"""Google for the expert's identity only (Wi Experts API contract §6.3):
first name, last name, verified email and avatar. No data scopes, no
refresh token, no ingestion and no new session - unlike /auth/callback,
which connects Gmail/Calendar.

    GET /api/me/expert/google/connect      → 307 to Google (or straight back, in mock mode)
    GET /auth/expert-google/callback       → 303 to EXPERT_ONBOARDING_RETURN_URL?google=connected|failed|taken

`state` is a short-lived JWT signed with the session key, bound to the
signed-in user and their expert, and single-use (auth store's used tokens).
The PKCE verifier waits in an HttpOnly cookie scoped to the callback path.
EXPERT_GOOGLE_MODE: off (default, 503) / live / mock (a fixed identity for
local runs, never in production).
"""
import asyncio
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import jwt
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from wi_common.config import get_settings as common_settings
from wi_common.db.models import Expert, User
from wi_common.db.session import db_manager
from wi_common.google import GoogleProfile
from wi_common.google.connections import oauth_manager
from wi_common.security import auth_store as store

from ..auth import CurrentUser, get_signed_in_user_or_none
from ..config import get_settings
from .router import _expert_of, fail, require_enabled

logger = logging.getLogger("wi_expert.expert_onboarding.google")

STATE_AUDIENCE = "wi-expert-google"
STATE_TTL = timedelta(minutes=10)
PKCE_COOKIE = "wi_expert_google_pkce"
MOCK_CODE = "mock"

router = APIRouter(prefix="/api/me/expert", tags=["expert-onboarding"], dependencies=[Depends(require_enabled)])
callback_router = APIRouter(tags=["expert-onboarding"], dependencies=[Depends(require_enabled)])


def _callback_path() -> str:
    return urlsplit(get_settings().app.expert_google_redirect_uri).path or "/auth/expert-google/callback"


def _issue_state(user_id: uuid.UUID, expert_id: uuid.UUID, mock: dict[str, str] | None) -> str:
    now = datetime.now(UTC)
    claims: dict[str, Any] = {"aud": STATE_AUDIENCE, "sub": str(user_id), "eid": str(expert_id),
                              "nonce": secrets.token_urlsafe(16), "iat": now, "exp": now + STATE_TTL}
    if mock:
        claims["mock"] = mock
    return jwt.encode(claims, get_settings().signing.key, algorithm="HS256")


def _read_state(state: str | None) -> dict[str, Any] | None:
    if not state:
        return None
    try:
        claims: dict[str, Any] = jwt.decode(state, get_settings().signing.key, algorithms=["HS256"],
                                            audience=STATE_AUDIENCE)
    except jwt.PyJWTError:
        return None
    return claims


def _back(result: str) -> RedirectResponse:
    """303 to the front's onboarding with ?google=<result>."""
    parts = urlsplit(get_settings().app.expert_onboarding_return_url)
    query = urlencode([*parse_qsl(parts.query), ("google", result)])
    response = RedirectResponse(urlunsplit(parts._replace(query=query)), status_code=303)
    response.delete_cookie(PKCE_COOKIE, path=_callback_path(), secure=True, httponly=True, samesite="lax")
    return response


@router.get("/google/connect")
async def connect_google(user: User = CurrentUser, mock_first_name: str | None = None,
                         mock_last_name: str | None = None, mock_email: str | None = None) -> RedirectResponse:
    """A browser navigation, not a fetch. The `mock_*` parameters only exist
    in mock mode, to pick the fake identity for a local run."""
    app = get_settings().app
    mode = app.expert_google()
    if mode == "off" or (mode == "live" and not common_settings().google.client_id):
        fail(503, "google_unavailable")
    async with db_manager.session() as session:
        expert = await _expert_of(session, user)
    if mode == "mock":
        mock = {"first_name": (mock_first_name or "Test")[:60], "last_name": (mock_last_name or "Expert")[:60],
                "email": (mock_email or f"expert-{str(expert.id)[:8]}@example.com")[:320]}
        state = _issue_state(user.id, expert.id, mock)
        return RedirectResponse(f"{_callback_path()}?{urlencode({'state': state, 'code': MOCK_CODE})}",
                                status_code=307)
    state = _issue_state(user.id, expert.id, None)
    url, verifier = oauth_manager.get_identity_authorization_url(app.expert_google_redirect_uri, state)
    response = RedirectResponse(url, status_code=307)
    response.set_cookie(PKCE_COOKIE, verifier, max_age=int(STATE_TTL.total_seconds()), path=_callback_path(),
                        httponly=True, secure=True, samesite="lax")
    return response


def _cut(value: str | None, limit: int) -> str | None:
    value = (value or "").strip()
    return value[:limit] if value else None


def _names(profile: GoogleProfile) -> tuple[str | None, str | None]:
    """Google's given/family names; else the full name split at the first
    space. A single name (common in India) leaves last_name empty."""
    first, last = profile.given_name, profile.family_name
    if not first and profile.name:
        first, _, rest = profile.name.strip().partition(" ")
        last = last or rest
    return _cut(first, 60), _cut(last, 60)


async def _profile(request: Request, mode: str, claims: dict[str, Any], code: str) -> GoogleProfile | None:
    if mode == "mock":
        mock = claims.get("mock") or {}
        return GoogleProfile(subject_id=f"mock-{claims['sub']}", email=mock.get("email", ""), email_verified=True,
                             given_name=mock.get("first_name"), family_name=mock.get("last_name"))
    verifier = request.cookies.get(PKCE_COOKIE)
    if not verifier:
        return None
    try:
        return await asyncio.to_thread(oauth_manager.exchange_identity_code, code,
                                       get_settings().app.expert_google_redirect_uri, verifier)
    except Exception:
        logger.warning("expert google exchange failed", exc_info=True)
        return None


def _picture(expert: Expert, picture: str | None) -> str | None:
    """The Google picture, unless the expert uploaded a photo: that one stays."""
    if (expert.avatar_url or "").startswith(f"/api/public/experts/{expert.id}/photo"):
        return expert.avatar_url
    return _cut(picture, 500)


@callback_router.get("/auth/expert-google/callback")
async def google_callback(request: Request, state: str | None = None, code: str | None = None,
                          error: str | None = None) -> RedirectResponse:
    mode = get_settings().app.expert_google()
    if mode == "off":
        fail(503, "google_unavailable")
    claims = _read_state(state)
    user = await get_signed_in_user_or_none(request)
    if error or not code or claims is None or user is None or claims["sub"] != str(user.id):
        return _back("failed")
    if (mode == "mock") != (code == MOCK_CODE and "mock" in claims):
        return _back("failed")
    if not await store.current().use_token(claims["nonce"], datetime.now(UTC) + STATE_TTL):
        return _back("failed")
    profile = await _profile(request, mode, claims, code)
    if profile is None or not profile.email_verified or not profile.email:
        return _back("failed")
    first, last = _names(profile)
    if not first:
        return _back("failed")

    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        if str(expert.id) != claims["eid"]:
            return _back("failed")
        taken = (await session.execute(
            select(Expert.id).where(Expert.google_sub == profile.subject_id, Expert.id != expert.id)
        )).first()
        if taken is not None:
            return _back("taken")   # one Google account per expert
        if expert.verified_name is None:   # once verified, the name is locked (§5.2)
            expert.first_name, expert.last_name = first, last
        expert.email, expert.google_sub = profile.email[:320], profile.subject_id
        expert.avatar_url = _picture(expert, profile.picture)
        expert.updated_at = datetime.now(UTC)
        logger.info("expert google connected", extra={"expert_id": str(expert.id), "mode": mode})
    return _back("connected")
