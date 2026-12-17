"""Connecting Swiggy: the one-time WhatsApp link, the OAuth round trip and its callback."""
import logging
import uuid

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import User
from wi_web_service.auth import swiggy_oauth
from wi_web_service.auth.session import (
    CurrentUser,
    get_signed_in_user_or_none,
    issue_session_cookie,
)
from wi_web_service.connectors.google_routes import use_link_token
from wi_web_service.legacy import ui

logger = logging.getLogger("wi_web_service")
router = APIRouter()

SWIGGY_STATE_COOKIE = "swiggy_oauth_state"
SWIGGY_PKCE_VERIFIER_COOKIE = "swiggy_oauth_pkce_verifier"
SWIGGY_USER_ID_COOKIE = "swiggy_oauth_user_id"

def _redirect_to_swiggy_consent(user_id: uuid.UUID) -> RedirectResponse:
    """Same shape as _redirect_to_google_consent, trimmed: Swiggy has no
    multi-source list and no Wi-side disclosure page requirement."""
    settings = get_data_access_settings()
    state = swiggy_oauth.generate_state()
    try:
        authorization_url, code_verifier = swiggy_oauth.build_authorization_url(
            settings.swiggy.redirect_uri, state
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    response = RedirectResponse(authorization_url)
    response.set_cookie(SWIGGY_STATE_COOKIE, state, max_age=600, httponly=True, secure=True, samesite="lax")
    response.set_cookie(SWIGGY_PKCE_VERIFIER_COOKIE, code_verifier, max_age=600, httponly=True, secure=True, samesite="lax")
    response.set_cookie(SWIGGY_USER_ID_COOKIE, str(user_id), max_age=600, httponly=True, secure=True, samesite="lax")
    return response


_EXPIRED_SWIGGY_LINK = "This link has expired or was already used - ask Wi to connect Swiggy again for a new one."


@router.get("/connect/swiggy", response_class=HTMLResponse, response_model=None)
async def connect_swiggy_page() -> HTMLResponse:
    """Same as GET /connect/whatsapp, for connecting Swiggy."""
    return HTMLResponse(ui.render_continue_page(
        "/connect/swiggy", "Connect Swiggy to Wi", "Continue to sign in to Swiggy.", _EXPIRED_SWIGGY_LINK,
    ))


@router.post("/connect/swiggy", response_class=HTMLResponse, response_model=None)
async def connect_swiggy_from_whatsapp(token: str = Form(...)) -> HTMLResponse | RedirectResponse:
    user_id = await use_link_token("connect_swiggy", token)
    if user_id is None:
        return HTMLResponse(ui.render_error_page(_EXPIRED_SWIGGY_LINK), status_code=400)
    redirect_response = _redirect_to_swiggy_consent(user_id)
    redirect_response.status_code = 303
    issue_session_cookie(redirect_response, user_id)
    return redirect_response


@router.get("/api/connectors/swiggy/connect", response_model=None)
async def connect_swiggy_from_workspace(request: Request, user: User = CurrentUser) -> RedirectResponse:
    """Redirects to Swiggy's consent screen for the signed-in session user."""
    return _redirect_to_swiggy_consent(user.id)


@router.get("/auth/swiggy/callback", response_class=HTMLResponse, response_model=None)
async def swiggy_callback(
    request: Request,
    code: str | None = Query(None, max_length=2048),
    state: str | None = Query(None, max_length=256),
    error: str | None = Query(None, max_length=200),
) -> HTMLResponse | RedirectResponse:
    if error:
        return HTMLResponse(ui.render_error_page(f"Swiggy returned an error: {error}"), status_code=400)
    if not code or not state:
        return HTMLResponse(ui.render_error_page("Missing code or state"), status_code=400)

    expected_state = request.cookies.get(SWIGGY_STATE_COOKIE)
    if not expected_state or state != expected_state:
        return HTMLResponse(ui.render_error_page("Invalid or expired OAuth state"), status_code=400)

    code_verifier = request.cookies.get(SWIGGY_PKCE_VERIFIER_COOKIE)
    user_id_raw = request.cookies.get(SWIGGY_USER_ID_COOKIE)
    if not code_verifier or not user_id_raw:
        return HTMLResponse(ui.render_error_page("Missing PKCE verifier or user"), status_code=400)

    settings = get_data_access_settings()
    try:
        await swiggy_oauth.complete_connection(
            code, settings.swiggy.redirect_uri, code_verifier, uuid.UUID(user_id_raw),
        )
    except ValueError as error:
        return HTMLResponse(ui.render_error_page(str(error)), status_code=400)

    if await get_signed_in_user_or_none(request) is not None:
        return RedirectResponse("/workspace", status_code=303)
    return RedirectResponse("/login", status_code=303)
