"""Sign in to Wi Experts with Google (D42, plan-onboarding-v2).

Only wi-web-service authenticates browsers, so the expert's Google round trip
lives here (D36). It reuses, without editing, `google_signin.find_or_create_account`
and `issue_session_cookie` from this package and the Google connection helpers in
`wi_common.google.connections`.

    GET /auth/expert-google/config             public: {onboarding_v2, signin_available}
    GET /auth/expert-google                    browser: 307 to Google (identity + Calendar)
    GET /auth/expert-google/signin-callback    back from Google: session + 303 to the front

One consent asks for who they are and Calendar (`calendar.events`, the same
scope the connector already uses). The user is resolved here first, by the
verified email (casefolded), and the connection is attached to that user:
`complete_connection` is not used whole because it would exchange the
one-time code a second time. Its own upsert is reused instead, with
`merge_scopes=True` so an existing Gmail grant survives.

With `EXPERT_ONBOARDING_V2_ENABLED` off every route here is a 404; with the
resolved mode off (`EXPERT_SIGNIN_MODE`, mock refused in production, live
without a Google client id) the routes answer 503 and the public config says
`signin_available: false`.

Never logged: emails, names, tokens or the code. Only ids and the mode.
"""
import asyncio
import logging
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode, urlsplit

import httpx
import jwt
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from wi_common.config import get_settings as common_settings
from wi_common.db.session import db_manager
from wi_common.google import GoogleProfile
from wi_common.google import connections as google_connections
from wi_common.security.service_auth import service_headers

from ..config import get_settings
from ..expert_gate.proxy import CONNECT_SECONDS, get_client
from . import store
from .google_signin import find_or_create_account
from .oauth import oauth_manager
from .session import issue_session_cookie

logger = logging.getLogger("wi_web_service.auth.expert_signin")

STATE_AUDIENCE = "wi-expert-signin"
STATE_TTL = timedelta(minutes=10)
FLOW_COOKIE = "wi_expert_signin"
MOCK_CODE = "mock"
SIGNED_IN = "/experts/onboarding"
START = "/experts/onboarding/start"
SIGNIN_PATH = "/internal/experts/signin"
GOOGLE_TIMEOUT_SECONDS = 30.0
# A fake refresh token for mock mode: nothing ever sends it to Google.
MOCK_REFRESH_TOKEN = "mock-refresh-token"  # noqa: S105  # nosec B105 - a mock value

_TIMEOUT = httpx.Timeout(connect=CONNECT_SECONDS, read=10.0, write=10.0, pool=CONNECT_SECONDS)

router = APIRouter(tags=["auth"])


class ExpertSigninConfigOut(BaseModel):
    onboarding_v2: bool
    signin_available: bool


class TooManyUsers(Exception):
    """The sign-up cap (MAX_USERS) is full."""


def _mode() -> str:
    """"live", "mock" or "off": the resolved mode, as expert_google() does."""
    mode = get_settings().app.expert_signin_mode.strip().lower()
    if mode == "mock" and get_settings().app.env == "production":
        return "off"
    if mode not in ("live", "mock"):
        return "off"
    if mode == "live" and not common_settings().google.client_id:
        return "off"
    return mode


def _require_v2() -> None:
    if not get_settings().app.expert_onboarding_v2_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


def _redirect_uri() -> str:
    return get_settings().app.expert_signin_redirect_uri


def _callback_path() -> str:
    return urlsplit(_redirect_uri()).path or "/auth/expert-google/signin-callback"


def _issue_state(nonce: str, tz: str | None, terms: str, mock_email: str | None) -> str:
    now = datetime.now(UTC)
    claims: dict[str, object] = {"aud": STATE_AUDIENCE, "nonce": nonce, "tz": tz, "terms": terms,
                                 "iat": now, "exp": now + STATE_TTL}
    if mock_email:
        claims["mock_email"] = mock_email
    return jwt.encode(claims, get_settings().session.secret_key, algorithm="HS256")


def _read_state(state: str | None) -> dict[str, object] | None:
    if not state:
        return None
    try:
        claims: dict[str, object] = jwt.decode(
            state, get_settings().session.secret_key, algorithms=["HS256"], audience=STATE_AUDIENCE,
        )
    except jwt.PyJWTError:
        return None
    if not isinstance(claims.get("nonce"), str) or not isinstance(claims.get("terms"), str):
        return None
    return claims


def _set_flow_cookie(response: Response, nonce: str, verifier: str) -> None:
    response.set_cookie(FLOW_COOKIE, f"{nonce}.{verifier}", max_age=int(STATE_TTL.total_seconds()),
                        path=_callback_path(), httponly=True, secure=True, samesite="lax")


def _clear_flow_cookie(response: Response) -> None:
    response.delete_cookie(FLOW_COOKIE, path=_callback_path(), secure=True, httponly=True, samesite="lax")


def _to_start(error: str) -> RedirectResponse:
    response = RedirectResponse(f"{START}?{urlencode({'google': error})}", status_code=303)
    _clear_flow_cookie(response)
    return response


def _mock_profile(claims: dict[str, object]) -> GoogleProfile:
    raw = str(claims.get("mock_email") or "expert@example.com").strip()
    email = raw.casefold() or "expert@example.com"
    parts = [part for part in re.split(r"[._-]+", email.split("@")[0]) if part]
    first = (parts[0].capitalize() if parts else "Expert")[:60]
    last = " ".join(part.capitalize() for part in parts[1:])[:60] or "Mock"
    return GoogleProfile(subject_id=f"mock-{email}", email=email, email_verified=True,
                         name=f"{first} {last}", given_name=first, family_name=last)


async def _store_user(profile: GoogleProfile, encrypted_refresh_token: str,
                      scopes: list[str]) -> tuple[uuid.UUID, uuid.UUID]:
    """The user (by verified email, casefolded) and its Google connection."""
    async with db_manager.session() as session:
        user, _created = await find_or_create_account(session, profile)
        if user is None:
            raise TooManyUsers
        user.last_login_at = datetime.now(UTC)
        connection, _ = await google_connections._upsert_connection(  # noqa: SLF001 - reused in place of complete_connection
            session, user.id, profile, encrypted_refresh_token, scopes, merge_scopes=True,
        )
        await google_connections._disconnect_other_demo_connections(  # noqa: SLF001 - same reason
            session, user.id, keep_connection_id=connection.id,
        )
        await session.flush()
        await session.refresh(connection)
        return user.id, connection.id


async def _connect(mode: str, claims: dict[str, object], code: str,
                   verifier: str) -> tuple[uuid.UUID, uuid.UUID, GoogleProfile]:
    if mode == "mock":
        profile = _mock_profile(claims)
        scopes = [*oauth_manager.IDENTITY_SCOPES, *oauth_manager.get_required_scopes(["calendar"])]
        encrypted = google_connections.encryption.encrypt({"refresh_token": MOCK_REFRESH_TOKEN})
        user_id, connection_id = await _store_user(profile, encrypted, scopes)
        return user_id, connection_id, profile
    scopes = oauth_manager.get_required_scopes(["calendar"])
    token_data = await asyncio.wait_for(
        oauth_manager.exchange_code_for_tokens(code, _redirect_uri(), scopes, verifier),
        timeout=GOOGLE_TIMEOUT_SECONDS,
    )
    profile = token_data["profile"]
    if not profile.email or not profile.email_verified:
        raise ValueError("Google did not return a verified email")
    encrypted = google_connections.encryption.encrypt({"refresh_token": token_data["refresh_token"] or ""})
    user_id, connection_id = await _store_user(profile, encrypted, token_data["scopes"])
    return user_id, connection_id, profile


def _names(profile: GoogleProfile) -> tuple[str, str | None]:
    first = (profile.given_name or "").strip()
    last = (profile.family_name or "").strip()
    if not first:
        parts = (profile.name or "").strip().split(maxsplit=1)
        first = parts[0] if parts else ""
        if len(parts) > 1 and not last:
            last = parts[1]
    first = (first or profile.email.split("@")[0] or "Expert")[:60]
    return first, last[:60] or None


def _signin_body(profile: GoogleProfile, user_id: uuid.UUID, connection_id: uuid.UUID,
                 claims: dict[str, object]) -> dict[str, object]:
    first, last = _names(profile)
    avatar = (profile.picture or "")[:500] or None
    return {
        "user_id": str(user_id),
        "google_connection_id": str(connection_id),
        "tz": claims.get("tz"),
        "terms_version": claims.get("terms"),
        "first_name": first,
        "last_name": last,
        "email": profile.email.strip().casefold(),
        "avatar_url": avatar,
        "google_sub": profile.subject_id,
    }


@router.get("/auth/expert-google/config", response_model=ExpertSigninConfigOut)
async def config(response: Response) -> ExpertSigninConfigOut:
    """What the expert front reads once at startup, before it has a session.
    Never cached: flipping a flag reaches the next load."""
    response.headers["Cache-Control"] = "no-store"
    return ExpertSigninConfigOut(
        onboarding_v2=get_settings().app.expert_onboarding_v2_enabled,
        signin_available=_mode() != "off",
    )


@router.get("/auth/expert-google", response_model=None)
async def start(
    tz: str | None = Query(default=None, max_length=64),
    terms: str = Query(min_length=1, max_length=32),
    mock_email: str | None = Query(default=None, max_length=320),
) -> RedirectResponse:
    """The Continue with Google button. `tz` and `terms` travel inside the
    signed state: the market and the accepted text are decided on return."""
    _require_v2()
    mode = _mode()
    if mode == "off":
        raise HTTPException(status_code=503, detail="Google sign-in is not available")
    nonce = secrets.token_urlsafe(16)
    fake_email = (mock_email or "expert@example.com")[:320] if mode == "mock" else None
    state = _issue_state(nonce, tz, terms, fake_email)
    if mode == "mock":
        response = RedirectResponse(f"{_callback_path()}?{urlencode({'state': state, 'code': MOCK_CODE})}",
                                    status_code=307)
        verifier = ""
    else:
        try:
            url, verifier = google_connections.build_authorization_url(["calendar"], _redirect_uri(), state)
        except ValueError as error:
            raise HTTPException(status_code=503, detail="Google sign-in is not available") from error
        response = RedirectResponse(url, status_code=307)
    _set_flow_cookie(response, nonce, verifier)
    return response


@router.get("/auth/expert-google/signin-callback", response_model=None)
async def signin_callback(
    request: Request,
    state: str | None = Query(default=None, max_length=4096),
    code: str | None = Query(default=None, max_length=2048),
    error: str | None = Query(default=None, max_length=200),
) -> RedirectResponse:
    """Back from Google: the session and a 303 to the onboarding, or the
    matching notice on the start screen. The session is issued only after
    wi-expert accepted the sign-in."""
    _require_v2()
    mode = _mode()
    if mode == "off":
        raise HTTPException(status_code=503, detail="Google sign-in is not available")
    claims = _read_state(state)
    nonce, _, verifier = (request.cookies.get(FLOW_COOKIE) or "").partition(".")
    if error or not code or claims is None or not nonce or not secrets.compare_digest(nonce, str(claims["nonce"])):
        return _to_start("failed")
    if (mode == "mock") != (code == MOCK_CODE and "mock_email" in claims):
        return _to_start("failed")
    if not await store.current().use_token(str(claims["nonce"]), datetime.now(UTC) + STATE_TTL):
        return _to_start("failed")
    try:
        user_id, connection_id, profile = await _connect(mode, claims, code, verifier)
    except TooManyUsers:
        return _to_start("full")
    except Exception as failure:  # noqa: BLE001 - the message could carry the code; only its type is logged
        logger.warning("expert google sign-in failed", extra={"mode": mode, "error": type(failure).__name__})
        return _to_start("failed")

    try:
        response = await get_client().post(
            SIGNIN_PATH, json=_signin_body(profile, user_id, connection_id, claims),
            headers=service_headers(), timeout=_TIMEOUT,
        )
    except httpx.HTTPError as failure:
        logger.error("expert server unavailable", extra={"route": SIGNIN_PATH, "error": type(failure).__name__})
        return _to_start("failed")
    if response.status_code == 409:
        return _to_start("terms")
    if response.status_code != 200:
        logger.error("expert server refused the sign-in", extra={"status": response.status_code})
        return _to_start("failed")

    redirect = RedirectResponse(SIGNED_IN, status_code=303)
    _clear_flow_cookie(redirect)
    issue_session_cookie(redirect, user_id)
    logger.info("signed in as an expert with google", extra={"user_id": str(user_id), "mode": mode})
    return redirect
