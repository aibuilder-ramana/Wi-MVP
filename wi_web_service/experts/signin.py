"""Sign in to Wi Experts with Google (D42, plan-onboarding-v2).

Only wi-web-service authenticates browsers, so the expert's Google round trip
lives here (D36). It reuses, without editing, `google_signin.find_or_create_account`
and `issue_session_cookie` from this package and the Google connection helpers in
`wi_common.google.connections`.

    GET /auth/expert-google/config             public: {onboarding_v2, signin_available, onboarding_v3}
    GET /auth/expert-google                    browser: review, then Google with the chosen apps
    GET /auth/expert-google/signin-callback    back from Google: session + 303 to the front

One consent asks for identity and Calendar, plus optional Gmail in v3. The user is resolved here first, by the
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
from sqlalchemy import select

from wi_common.config import get_settings as common_settings
from wi_common.db.models import GoogleConnection, GoogleConnectionStatus, User
from wi_common.db.session import db_manager
from wi_common.google import GoogleProfile
from wi_common.google import connections as google_connections
from wi_common.google.permissions import CALENDAR_WRITE
from wi_common.security.service_auth import service_headers
from wi_web_service.auth import store
from wi_web_service.auth.cookie_domain import on_this_host
from wi_web_service.auth.google_signin import find_or_create_account
from wi_web_service.auth.oauth import oauth_manager
from wi_web_service.auth.session import CurrentUser, get_signed_in_user_or_none, issue_session_cookie
from wi_web_service.config import get_settings
from wi_web_service.connectors.google_review import review_page
from wi_web_service.experts.gate.proxy import CONNECT_SECONDS, get_client

logger = logging.getLogger("wi_web_service.experts.signin")

STATE_AUDIENCE = "wi-expert-signin"
STATE_TTL = timedelta(minutes=10)
FLOW_COOKIE = "wi_expert_signin"
MOCK_CODE = "mock"
SIGNED_IN = "/experts/onboarding"
START = "/experts/onboarding/start"
SIGNIN_PATH = "/internal/experts/signin"
# v3 (the sign-up canvas, owner 2026-12-16): Google connects to the account
# already signed in with WhatsApp, asks for Gmail and Calendar, and the
# person goes back to the sign-up page; the terms come at its end.
V3_RETURN = "/expert"
V3_SOURCES = ["gmail", "calendar"]
GOOGLE_TIMEOUT_SECONDS = 30.0
# A fake refresh token for mock mode: nothing ever sends it to Google.
MOCK_REFRESH_TOKEN = "mock-refresh-token"  # noqa: S105  # nosec B105 - a mock value

_TIMEOUT = httpx.Timeout(connect=CONNECT_SECONDS, read=10.0, write=10.0, pool=CONNECT_SECONDS)

router = APIRouter(tags=["auth"])


class ExpertSigninConfigOut(BaseModel):
    onboarding_v2: bool
    signin_available: bool
    # v3: sign-up lives in the user app (/expert); the expert app sends people there.
    onboarding_v3: bool = False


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
    return on_this_host(get_settings().app.expert_signin_redirect_uri)


def _callback_path() -> str:
    return urlsplit(_redirect_uri()).path or "/auth/expert-google/signin-callback"


def _v3() -> bool:
    app = get_settings().app
    return app.expert_onboarding_v2_enabled and app.expert_onboarding_v3_enabled


def _issue_state(
    tz: str | None, terms: str, mock_email: str | None, uid: str | None, *, gmail: bool,
) -> tuple[str, str]:
    nonce = secrets.token_urlsafe(16)
    now = datetime.now(UTC)
    claims: dict[str, object] = {"aud": STATE_AUDIENCE, "nonce": nonce, "tz": tz, "terms": terms,
                                 "iat": now, "exp": now + STATE_TTL}
    if uid:
        claims["gmail"] = gmail
        claims["uid"] = uid          # v3: the signed-in account Google attaches to
    if mock_email:
        claims["mock_email"] = mock_email
    return nonce, jwt.encode(claims, get_settings().session.secret_key, algorithm="HS256")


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


def _to_start(error: str, v3: bool = False) -> RedirectResponse:
    response = RedirectResponse(f"{V3_RETURN if v3 else START}?{urlencode({'google': error})}", status_code=303)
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


async def _store_user(
    profile: GoogleProfile, encrypted_refresh_token: str, scopes: list[str], uid: str | None = None,
    *, calendar_only: bool = False,
) -> tuple[uuid.UUID, uuid.UUID]:
    """The user (v3: the signed-in account `uid`; else by verified email,
    casefolded) and its Google connection."""
    async with db_manager.session() as session:
        if uid:
            user = await session.get(User, uuid.UUID(uid))
            if user is None:
                raise ValueError("the signed-in account is gone")
        else:
            user, _created = await find_or_create_account(session, profile)
        if user is None:
            raise TooManyUsers
        connection, _ = await google_connections._upsert_connection(  # noqa: SLF001 - same grant policy as the user app
            session, user.id, profile, encrypted_refresh_token, scopes, merge_scopes=calendar_only,
        )
        user.last_login_at = datetime.now(UTC)
        google_connections.apply_google_identity(user, profile.email.strip().casefold(),
                                                 profile.name, profile.picture)
        await session.flush()
        await session.refresh(connection)
        return user.id, connection.id


async def _connect(mode: str, claims: dict[str, object], code: str,
                   verifier: str) -> tuple[uuid.UUID, uuid.UUID, GoogleProfile]:
    uid = str(claims["uid"]) if claims.get("uid") else None
    # A v3 flow already in flight at deploy time requested both.
    calendar_only = not uid or claims.get("gmail", True) is False
    sources = ["calendar"] if calendar_only else V3_SOURCES
    if mode == "mock":
        profile = _mock_profile(claims)
        scopes = [*oauth_manager.IDENTITY_SCOPES, *oauth_manager.get_required_scopes(sources)]
        encrypted = google_connections.encryption.encrypt({"refresh_token": MOCK_REFRESH_TOKEN})
        user_id, connection_id = await _store_user(profile, encrypted, scopes, uid, calendar_only=calendar_only)
        return user_id, connection_id, profile
    scopes = oauth_manager.get_required_scopes(sources)
    token_data = await asyncio.wait_for(
        oauth_manager.exchange_code_for_tokens(code, _redirect_uri(), scopes, verifier),
        timeout=GOOGLE_TIMEOUT_SECONDS,
    )
    profile = token_data["profile"]
    if not profile.email or not profile.email_verified:
        raise ValueError("Google did not return a verified email")
    google_connections.require_booking_access(token_data["scopes"])
    encrypted = google_connections.encrypt_grant(token_data["refresh_token"])
    user_id, connection_id = await _store_user(
        profile, encrypted, token_data["scopes"], uid, calendar_only=calendar_only,
    )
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
        "terms_version": claims.get("terms") or None,       # v3: none here, accepted at the end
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
        onboarding_v3=_v3(),
    )


@router.get("/experts/calendar/google/connect", response_model=None)
async def review_calendar(user: User = CurrentUser) -> Response:
    """Also handles old Calendar links, before the expert app catch-all."""
    return review_page("booking")


@router.get("/auth/expert-google", response_model=None)
async def start(
    request: Request,
    tz: str | None = Query(default=None, max_length=64),
    terms: str = Query(default="", max_length=32),
    mock_email: str | None = Query(default=None, max_length=320),
    sources: str | None = Query(default=None, max_length=64),
) -> Response:
    """The Continue with Google button. `tz` and `terms` travel inside the
    signed state: the market and the accepted text are decided on return.
    v3: only for someone signed in (with WhatsApp); Google attaches to that
    account and asks for Calendar and optionally Gmail; no terms yet."""
    _require_v2()
    mode = _mode()
    if mode == "off":
        raise HTTPException(status_code=503, detail="Google sign-in is not available")
    uid = None
    if _v3():
        user = await get_signed_in_user_or_none(request)
        if user is None:
            return RedirectResponse(V3_RETURN, status_code=303)
        uid = str(user.id)
    elif not terms:
        raise HTTPException(status_code=422, detail="terms required")
    if sources is None:
        return review_page("expert" if uid else "calendar")
    if sources != "calendar" and not (uid and sources == ",".join(V3_SOURCES)):
        raise HTTPException(status_code=400, detail="Choose Calendar to continue with expert signup.")
    fake_email = (mock_email or "expert@example.com")[:320] if mode == "mock" else None
    nonce, state = _issue_state(tz, terms, fake_email, uid, gmail=sources != "calendar")
    if mode == "mock":
        response = RedirectResponse(f"{_callback_path()}?{urlencode({'state': state, 'code': MOCK_CODE})}",
                                    status_code=307)
        verifier = ""
    else:
        try:
            url, verifier = google_connections.build_authorization_url(sources.split(","), _redirect_uri(), state)
        except ValueError as error:
            raise HTTPException(status_code=503, detail="Google sign-in is not available") from error
        response = RedirectResponse(url, status_code=307)
    _set_flow_cookie(response, nonce, verifier)
    return response


async def _refusal(request: Request, mode: str, claims: dict[str, object] | None, code: str | None,
                   error: str | None) -> str:
    """Why this return from Google can't be used ("" when it can): "denied"
    when the person declined Google's consent (v3 shows its own screen),
    else "failed" - a bad or reused state, a browser that didn't start it,
    or (v3) an account other than the one that started it."""
    if error:
        return "denied" if error == "access_denied" and claims and claims.get("uid") else "failed"
    nonce = (request.cookies.get(FLOW_COOKIE) or "").partition(".")[0]
    if not code or claims is None or not nonce or not secrets.compare_digest(nonce, str(claims["nonce"])):
        return "failed"
    if (mode == "mock") != (code == MOCK_CODE and "mock_email" in claims):
        return "failed"
    if not await store.current().use_token(str(claims["nonce"]), datetime.now(UTC) + STATE_TTL):
        return "failed"
    if claims.get("uid"):
        signed_in = await get_signed_in_user_or_none(request)
        if signed_in is None or str(signed_in.id) != str(claims["uid"]):
            return "failed"
    return ""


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
    v3 = bool(claims and claims.get("uid"))
    verifier = request.cookies.get(FLOW_COOKIE, "").partition(".")[2]
    refused = await _refusal(request, mode, claims, code, error)
    if refused or claims is None or code is None:
        return _to_start(refused or "failed", v3)
    try:
        user_id, connection_id, profile = await _connect(mode, claims, code, verifier)
    except google_connections.CalendarNotGranted:
        return _to_start("permission", v3)
    except google_connections.DifferentGoogleAccount:
        return _to_start("account", v3)
    except TooManyUsers:
        return _to_start("full", v3)
    except Exception as failure:  # noqa: BLE001 - the message could carry the code; only its type is logged
        logger.warning("expert google sign-in failed", extra={"mode": mode, "error": type(failure).__name__})
        return _to_start("failed", v3)

    try:
        response = await get_client().post(
            SIGNIN_PATH, json=_signin_body(profile, user_id, connection_id, claims),
            headers=service_headers(), timeout=_TIMEOUT,
        )
    except httpx.HTTPError as failure:
        logger.error("expert server unavailable", extra={"route": SIGNIN_PATH, "error": type(failure).__name__})
        return _to_start("failed", v3)
    if response.status_code == 409:
        return _to_start("terms", v3)
    if response.status_code != 200:
        logger.error("expert server refused the sign-in", extra={"status": response.status_code})
        return _to_start("failed", v3)

    redirect = RedirectResponse(f"{V3_RETURN}?google=ok" if v3 else SIGNED_IN, status_code=303)
    _clear_flow_cookie(redirect)
    issue_session_cookie(redirect, user_id)
    logger.info("signed in as an expert with google", extra={"user_id": str(user_id), "mode": mode})
    return redirect


class UseConnectedIn(BaseModel):
    tz: str | None = None


@router.get("/auth/expert-google/connected", response_model=None)
async def connected_google(request: Request) -> dict[str, object]:
    """v3: the Google account this signed-in person already connected (as a
    user), and whether it can serve the expert side as it is (Calendar for
    consultations). The sign-up offers "Continue with <email>" then."""
    _require_v2()
    user = await get_signed_in_user_or_none(request)
    if user is None or not _v3():
        return {"connected": False}
    connection = await _active_connection(user.id)
    if connection is None:
        return {"connected": False}
    return {"connected": True, "email": connection.google_email,
            "ready": bool(CALENDAR_WRITE.intersection(connection.granted_scopes or []))}


@router.post("/auth/expert-google/use-connected", response_model=None)
async def use_connected_google(body: UseConnectedIn, request: Request) -> dict[str, object]:
    """v3: become an expert with the Google account already connected as a
    user (owner, 2026-12-17: one Google account serves both sides) - no
    second consent. 409 when it lacks Calendar: the sign-up then asks Google
    for it (Connect Google adds it to the same connection)."""
    _require_v2()
    if not _v3():
        raise HTTPException(status_code=404, detail="Not Found")
    user = await get_signed_in_user_or_none(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Not signed in")
    connection = await _active_connection(user.id)
    if connection is None or not CALENDAR_WRITE.intersection(connection.granted_scopes or []):
        raise HTTPException(status_code=409, detail="Connect Google with Calendar first.")
    parts = (connection.display_name or user.name or connection.google_email.split("@")[0]).strip().split(maxsplit=1)
    payload = {
        "user_id": str(user.id), "google_connection_id": str(connection.id), "tz": body.tz,
        "terms_version": None, "first_name": (parts[0] if parts else "Expert")[:60],
        "last_name": (parts[1] if len(parts) > 1 else None), "email": connection.google_email.strip().casefold(),
        "avatar_url": (user.avatar_url or "")[:500] or None, "google_sub": connection.google_subject_id,
    }
    try:
        response = await get_client().post(SIGNIN_PATH, json=payload, headers=service_headers(), timeout=_TIMEOUT)
    except httpx.HTTPError as failure:
        logger.error("expert server unavailable", extra={"route": SIGNIN_PATH, "error": type(failure).__name__})
        raise HTTPException(status_code=503, detail="Please try again in a moment.") from failure
    if response.status_code != 200:
        logger.error("expert server refused the connected google", extra={"status": response.status_code})
        raise HTTPException(status_code=502, detail="Something went wrong. Please try again.")
    logger.info("expert made from the connected google", extra={"user_id": str(user.id)})
    return {"status": "ok"}


async def _active_connection(user_id: uuid.UUID) -> GoogleConnection | None:
    async with db_manager.session() as session:
        return (await session.execute(
            select(GoogleConnection).where(GoogleConnection.user_id == user_id,
                                           GoogleConnection.status == GoogleConnectionStatus.ACTIVE)
            .order_by(GoogleConnection.connected_at.desc()).limit(1)
        )).scalar_one_or_none()
