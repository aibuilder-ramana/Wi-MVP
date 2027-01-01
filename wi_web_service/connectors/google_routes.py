"""Connecting Google: the consent page, the OAuth round trip and its callback,
and the one-time WhatsApp link that starts it (/connect/whatsapp)."""
import asyncio
import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import User
from wi_common.google.connections import DifferentGoogleAccount, IncompleteGrant
from wi_common.google.permissions import CALENDAR_READ, GMAIL_READ
from wi_common.security.whatsapp_signing import expires_at as whatsapp_token_expires_at
from wi_common.security.whatsapp_signing import verify_token as verify_whatsapp_token
from wi_web_service.api.google_connected import notify_google_connected, register_gmail_watch
from wi_web_service.auth import google_signin, oauth, store
from wi_web_service.auth.cookie_domain import on_this_host
from wi_web_service.auth.oauth import AVAILABLE_SOURCES
from wi_web_service.auth.session import (
    CurrentUser,
    get_signed_in_user_or_none,
    issue_session_cookie,
)
from wi_web_service.connectors.google_review import review_page, whatsapp_handoff
from wi_web_service.fronts import user_app as user_front
from wi_web_service.legacy import ui

logger = logging.getLogger("wi_web_service")
router = APIRouter()

STATE_COOKIE = "oauth_state"
SOURCES_COOKIE = "oauth_sources"
PKCE_VERIFIER_COOKIE = "oauth_pkce_verifier"
# Pins the grant to the account that initiated the review.
ONBOARDING_USER_ID_COOKIE = "wi_onboarding_user_id"


def _begin_consent(sources: str, user_id: uuid.UUID, *, whatsapp: bool = False) -> Response:
    """Use the signed-in account or the account proven by the WhatsApp link."""
    requested = sources.split(",")
    settings = get_data_access_settings()
    state = oauth.generate_state()

    try:
        authorization_url, code_verifier = oauth.build_authorization_url(
            requested, on_this_host(settings.google.redirect_uri), state
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    response: Response = whatsapp_handoff(authorization_url) if whatsapp else RedirectResponse(authorization_url)
    # Short-lived, httponly: only used to verify the callback isn't a forged
    # request, never read by client-side JS. code_verifier is PKCE state -
    # Google requires it match what produced the code_challenge in this
    # same authorization_url, and the callback's Flow instance has no way
    # to know it otherwise (see GoogleOAuthManager.get_authorization_url).
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, secure=True, samesite="lax")
    response.set_cookie(SOURCES_COOKIE, sources, max_age=600, httponly=True, secure=True, samesite="lax")
    response.set_cookie(PKCE_VERIFIER_COOKIE, code_verifier, max_age=600, httponly=True, secure=True, samesite="lax")
    response.set_cookie(
        ONBOARDING_USER_ID_COOKIE, str(user_id),
        max_age=600, httponly=True, secure=True, samesite="lax",
    )
    return response


async def use_link_token(purpose: str, token: str) -> uuid.UUID | None:
    """The user a one-time WhatsApp link signs in, or None if it's invalid,
    expired or already used. Each link works once (CASA 1.3.2): the first
    use is recorded until the token would have expired anyway."""
    user_id = verify_whatsapp_token(purpose, token)
    expiry = whatsapp_token_expires_at(token)
    if user_id is None or expiry is None:
        return None
    if not await store.current().use_token(f"{purpose}:{token}", expiry):
        logger.warning("one-time link reused", extra={"purpose": purpose})
        return None
    return user_id


@router.get("/connect/whatsapp", response_class=HTMLResponse, response_model=None)
async def connect_from_whatsapp_page() -> HTMLResponse:
    """A link preview must never sign in the user or spend the one-time token."""
    return review_page("whatsapp")


def _validate_sources(sources: str) -> None:
    requested = sources.split(",")
    if not set(requested) <= set(AVAILABLE_SOURCES) or len(set(requested)) != len(requested):
        raise HTTPException(status_code=400, detail="Unknown source or repeated Google app.")


_EXPIRED_CONNECT_LINK = "This link has expired or was already used - message Wi on WhatsApp again for a new one."


@router.post("/connect/whatsapp", response_class=HTMLResponse, response_model=None)
async def connect_from_whatsapp(
    token: str = Form(...), sources: str = Form(default=",".join(AVAILABLE_SOURCES), max_length=64),
) -> Response:
    """Uses the link once: issues a session for that user with no OTP step
    (Meta already proved phone ownership by delivering the message), then
    goes straight into the Google consent flow."""
    _validate_sources(sources)
    user_id = await use_link_token("connect", token)
    if user_id is None:
        return HTMLResponse(ui.render_error_page(_EXPIRED_CONNECT_LINK), status_code=400)
    response = _begin_consent(sources, user_id, whatsapp=True)
    issue_session_cookie(response, user_id)
    return response


@router.get("/connect/google", response_class=HTMLResponse)
@router.get("/api/connectors/google/connect", response_class=HTMLResponse)
async def connect_google(
    sources: str = Query(default=",".join(AVAILABLE_SOURCES), max_length=64),
    user: User = CurrentUser,
) -> HTMLResponse:
    """Chat, workspace, retry and direct links all review permissions first."""
    _validate_sources(sources)
    return review_page("user")


@router.get("/connect/google/start", response_model=None)
async def start_google(
    sources: str = Query(max_length=64),
    user: User = CurrentUser,
) -> Response:
    """Create state and PKCE only after the user confirms their selection."""
    _validate_sources(sources)
    return _begin_consent(sources, user.id)


async def _after_consent(user_id: str, needs_sync: bool) -> None:
    """A slow WhatsApp replay must not delay subscription setup or vice versa."""
    tasks = {"notification": notify_google_connected(user_id)}
    if needs_sync:
        tasks["watch"] = register_gmail_watch(user_id)
    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
    for task, result in zip(tasks, results, strict=True):
        if isinstance(result, Exception):
            logger.warning("Google post-consent %s failed (%s)", task, type(result).__name__)


def _consent_error(error: str) -> HTMLResponse:
    cancelled = error == "access_denied"
    message = ("You can keep using Wi and connect Google later." if cancelled
               else "Google couldn't complete your request. Please try again.")
    return HTMLResponse(ui.google_connection_error(message, cancelled=cancelled), status_code=400)


@router.get("/auth/callback", response_class=HTMLResponse, response_model=None)
async def google_callback(
    request: Request,
    background_tasks: BackgroundTasks,
    code: str | None = Query(None, max_length=2048),
    state: str | None = Query(None, max_length=512),
    error: str | None = Query(None, max_length=200),
) -> HTMLResponse | RedirectResponse:
    # Continue with Google comes back here too (GOOGLE_SIGNIN_REDIRECT_URI may
    # be this same registered address): its state is google_signin's signed token.
    if google_signin.is_signin_state(state):
        return await google_signin.callback(request, state=state, code=code, error=error)
    if error:
        return _consent_error(error)
    if not code or not state or state != request.cookies.get(STATE_COOKIE):
        return HTMLResponse(ui.google_connection_error("Your connection link expired. Please start again."), status_code=400)

    sources_raw = request.cookies.get(SOURCES_COOKIE, ",".join(AVAILABLE_SOURCES))
    sources: list[str] = [s.strip() for s in sources_raw.split(",") if s.strip()]
    code_verifier = request.cookies.get(PKCE_VERIFIER_COOKIE)

    onboarding_user_id_raw = request.cookies.get(ONBOARDING_USER_ID_COOKIE)
    try:
        onboarding_user_id = uuid.UUID(onboarding_user_id_raw) if onboarding_user_id_raw else None
    except ValueError:
        return HTMLResponse(ui.google_connection_error("Your connection link expired. Please start again."), status_code=400)

    settings = get_data_access_settings()
    try:
        connection, _ = await oauth.complete_connection(
            code, on_this_host(settings.google.redirect_uri), sources, code_verifier, onboarding_user_id
        )
    except (IncompleteGrant, DifferentGoogleAccount) as failure:
        return HTMLResponse(ui.google_connection_error(str(failure)), status_code=400)
    except ValueError:
        return HTMLResponse(ui.google_connection_error(
            "We couldn't verify your Google account. Please start again.",
        ), status_code=400)
    except Exception as failure:  # noqa: BLE001 - never display or log provider details
        logger.warning("Google callback failed (%s)", type(failure).__name__)
        return HTMLResponse(ui.google_connection_error(
            "Wi couldn't finish connecting Google. Please try again in a moment.",
        ), status_code=503)

    needs_sync = bool((GMAIL_READ | CALENDAR_READ).intersection(connection.granted_scopes))
    background_tasks.add_task(_after_consent, str(connection.user_id), needs_sync)

    # Both entry points establish a session. It can expire during consent.
    if await get_signed_in_user_or_none(request) is not None:
        # Back to the chat, which runs the request that was waiting for
        # Google (owner, 2026-12-16; api/chat.py /replay).
        return RedirectResponse("/?connected=google" if user_front.available() else "/workspace", status_code=303)
    return RedirectResponse("/login", status_code=303)
