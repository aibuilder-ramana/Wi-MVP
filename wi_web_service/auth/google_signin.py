"""Sign in with Google - the only way into the website (/login).

Identity only: Google says who this is (verified email, name, picture) and
nothing else - no Gmail or Calendar access and no refresh token. Connecting
those is still /connect/google.

    GET /auth/google            -> 307 to Google (mock mode: straight to the callback)
    GET /auth/google/callback   -> the session cookie and 303 to / (the chat),
                                   (or /auth/callback, Connect Google's address, when
                                   GOOGLE_SIGNIN_REDIRECT_URI is that one: main.py hands it here)
                                   or 303 to /login?error=failed|full

Which account: the Wi user that already has this Google account connected
(by Google's permanent account id); else the user with this verified email;
else a new account with that email, name and picture - no phone number yet
(the cap, MAX_USERS, applies). Existing users who connected Google on
WhatsApp therefore land in their own account.

A guest (auth/guest.py: the free messages before signing in) carries over:
when the Google account is new, the guest account itself becomes it (same
id, so its conversation simply continues); when the Google account already
has a Wi account, the guest is folded into it (auth/merge.py).

Against login CSRF the flow is bound to the browser that started it: the
state is a short-lived signed JWT whose nonce must match the one in an
HttpOnly cookie set by /auth/google, and it is single-use (auth store).

GOOGLE_SIGNIN_MODE: off (default: 503) / live (GOOGLE_SIGNIN_REDIRECT_URI,
registered in the Google OAuth client) / mock (a fixed identity, for local
runs and tests; never in production).
"""
import asyncio
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit

import jwt
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common import credits
from wi_common.config import get_settings as common_settings
from wi_common.db.models import GoogleConnection, GoogleConnectionStatus, User, UserStatus
from wi_common.db.session import db_manager
from wi_common.google import GoogleProfile
from wi_common.utils.phone import count_active_users, generate_unique_invite_code
from wi_web_service.auth import guest, store
from wi_web_service.auth.cookie_domain import on_this_host
from wi_web_service.auth.merge import merge_accounts
from wi_web_service.auth.oauth import oauth_manager
from wi_web_service.auth.session import issue_session_cookie
from wi_web_service.config import get_settings

logger = logging.getLogger("wi_web_service.auth.google_signin")

STATE_AUDIENCE = "wi-google-signin"
STATE_TTL = timedelta(minutes=10)
FLOW_COOKIE = "wi_google_signin"
MOCK_CODE = "mock"
SIGNED_IN = "/"

router = APIRouter(tags=["auth"])


def _callback_path() -> str:
    return urlsplit(get_settings().app.google_signin_redirect_uri).path or "/auth/google/callback"


def _mode() -> str:
    mode = get_settings().app.google_signin()
    if mode == "live" and not common_settings().google.client_id:
        return "off"
    return mode


def signin_available() -> bool:
    """Whether /login shows Continue with Google (else the phone code)."""
    return _mode() != "off"


def _issue_state(nonce: str, mock_email: str | None) -> str:
    now = datetime.now(UTC)
    claims: dict[str, Any] = {"aud": STATE_AUDIENCE, "nonce": nonce, "iat": now, "exp": now + STATE_TTL}
    if mock_email:
        claims["mock_email"] = mock_email
    return jwt.encode(claims, get_settings().session.secret_key, algorithm="HS256")


def is_signin_state(state: str | None) -> bool:
    """Whether a Google callback belongs to sign-in: Connect Google's
    /auth/callback may be the sign-in's return address as well, and only
    sign-in's state is this signed token."""
    return _read_state(state) is not None


def _read_state(state: str | None) -> dict[str, Any] | None:
    if not state:
        return None
    try:
        claims: dict[str, Any] = jwt.decode(state, get_settings().session.secret_key, algorithms=["HS256"],
                                            audience=STATE_AUDIENCE)
    except jwt.PyJWTError:
        return None
    return claims


def _to_login(error: str) -> RedirectResponse:
    response = RedirectResponse(f"/login?{urlencode({'error': error})}", status_code=303)
    response.delete_cookie(FLOW_COOKIE, path=_callback_path(), secure=True, httponly=True, samesite="lax")
    return response


@router.get("/auth/google")
async def start(mock_email: str | None = None) -> RedirectResponse:
    """A browser navigation (the Continue with Google button). mock_email
    picks the fake identity in mock mode only."""
    mode = _mode()
    if mode == "off":
        raise HTTPException(503, "Google sign-in is not available")
    nonce = secrets.token_urlsafe(16)
    if mode == "mock":
        state = _issue_state(nonce, (mock_email or "someone@example.com")[:320])
        response = RedirectResponse(f"{_callback_path()}?{urlencode({'state': state, 'code': MOCK_CODE})}",
                                    status_code=307)
        verifier = ""
    else:
        url, verifier = oauth_manager.get_identity_authorization_url(
            on_this_host(get_settings().app.google_signin_redirect_uri), _issue_state(nonce, None))
        response = RedirectResponse(url, status_code=307)
    response.set_cookie(FLOW_COOKIE, f"{nonce}.{verifier}", max_age=int(STATE_TTL.total_seconds()),
                        path=_callback_path(), httponly=True, secure=True, samesite="lax")
    return response


async def _profile(mode: str, claims: dict[str, Any], code: str, verifier: str) -> GoogleProfile | None:
    if mode == "mock":
        email = claims.get("mock_email") or ""
        return GoogleProfile(subject_id=f"mock-{email}", email=email, email_verified=True,
                             name=email.split("@")[0] or None)
    try:
        return await asyncio.to_thread(oauth_manager.exchange_identity_code, code,
                                       on_this_host(get_settings().app.google_signin_redirect_uri), verifier)
    except Exception:
        logger.warning("google sign-in exchange failed", exc_info=True)
        return None


async def find_or_create_account(session: AsyncSession, profile: GoogleProfile,
                                 guest_id: uuid.UUID | None = None) -> tuple[User | None, bool]:
    """(the account for this Google identity, whether it is new); (None,
    False) when a new account would pass the cap. A new account reuses the
    guest account `guest_id` when there is one. The caller commits."""
    live = User.status != UserStatus.DELETED
    user = (await session.execute(
        select(User).join(GoogleConnection, GoogleConnection.user_id == User.id)
        .where(GoogleConnection.google_subject_id == profile.subject_id,
               GoogleConnection.status != GoogleConnectionStatus.DISCONNECTED, live)
        .order_by(GoogleConnection.connected_at)
    )).scalars().first()
    email = profile.email.strip().casefold()
    if user is None:
        user = (await session.execute(select(User).where(func.lower(User.email) == email, live))).scalars().first()
    if user is not None:
        user.name = user.name or (profile.name or "")[:255] or None
        user.avatar_url = user.avatar_url or (profile.picture or "")[:500] or None
        return user, False
    if await count_active_users(session) >= get_settings().app.max_users:
        return None, False
    visitor = await session.get(User, guest_id) if guest_id else None
    if visitor is not None and guest.is_guest(visitor):
        visitor.email = email[:320]
        visitor.name = (profile.name or "")[:255] or None
        visitor.avatar_url = (profile.picture or "")[:500] or None
        visitor.preferences = {k: v for k, v in (visitor.preferences or {}).items() if k not in ("guest", "guest_messages")}
        await credits.grant(session, visitor.id)
        return visitor, True
    user = User(email=email[:320], name=(profile.name or "")[:255] or None,
                avatar_url=(profile.picture or "")[:500] or None,
                invite_code=await generate_unique_invite_code(session))
    session.add(user)
    await session.flush()
    await credits.grant(session, user.id)
    return user, True


@router.get("/auth/google/callback")
async def callback(request: Request, state: str | None = None, code: str | None = None,
                   error: str | None = None) -> RedirectResponse:
    mode = _mode()
    if mode == "off":
        raise HTTPException(503, "Google sign-in is not available")
    claims = _read_state(state)
    nonce, _, verifier = (request.cookies.get(FLOW_COOKIE) or "").partition(".")
    if error or not code or claims is None or not nonce or not secrets.compare_digest(nonce, claims["nonce"]):
        return _to_login("failed")
    if (mode == "mock") != (code == MOCK_CODE and "mock_email" in claims):
        return _to_login("failed")
    if not await store.current().use_token(claims["nonce"], datetime.now(UTC) + STATE_TTL):
        return _to_login("failed")
    profile = await _profile(mode, claims, code, verifier)
    if profile is None or not profile.email_verified or not profile.email:
        return _to_login("failed")
    visitor = await guest.guest_or_none(request)
    try:
        async with db_manager.session() as session:
            user, created = await find_or_create_account(session, profile, visitor.id if visitor else None)
            if user is None:
                return _to_login("full")
            user.last_login_at = datetime.now(UTC)
            user_id = user.id
            await session.commit()
    except IntegrityError:
        logger.warning("google sign-in could not create the account", exc_info=True)
        return _to_login("failed")
    if visitor is not None and visitor.id != user_id:
        await merge_accounts(visitor.id, user_id)   # the guest's messages join the account it signed in to
    logger.info("signed in with google", extra={"user_id": str(user_id), "new_account": created, "mode": mode,
                                                "from_guest": visitor is not None})
    response = RedirectResponse(SIGNED_IN, status_code=303)
    if visitor is not None:
        guest.clear_guest_cookie(response)
    response.delete_cookie(FLOW_COOKIE, path=_callback_path(), secure=True, httponly=True, samesite="lax")
    issue_session_cookie(response, user_id)
    return response
