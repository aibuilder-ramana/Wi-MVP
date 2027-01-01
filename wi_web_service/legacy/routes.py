"""The site's home (/) and the old server-rendered pages (app_ui.py): each serves
the user app when its build is there, else the old page. Kept until retired."""
import logging

from fastapi import APIRouter, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse

from wi_web_service.auth.session import (
    get_signed_in_user_or_none,
)
from wi_web_service.config import get_settings
from wi_web_service.fronts import user_app as user_front
from wi_web_service.legacy import app_ui

logger = logging.getLogger("wi_web_service")
router = APIRouter()

@router.get("/", response_model=None)
async def landing_page(request: Request) -> Response:
    """Signed in: the chat with Wi (user_front.py; the old workspace without
    that build). A visitor gets the chat too (auth/guest.py): a few free
    messages, then sign up with the WhatsApp code. Without the build, the
    welcome page - pick ChatGPT or WhatsApp; no sign-up form
    (app_ui.render_welcome_page)."""
    if await get_signed_in_user_or_none(request) is not None:
        return await user_front.page(request, "") or RedirectResponse("/workspace")
    if (chat := user_front.home_for_visitor()) is not None:
        return chat
    settings = get_settings()
    return HTMLResponse(app_ui.render_welcome_page(
        settings.meta_whatsapp.display_number, settings.app.chatgpt_app_url,
        settings.mcp.public_url.rstrip("/") + "/mcp",
    ))



# --------------------------------------------------------------------------
# Signed-in app pages (app_ui.py) - /settings and /workspace are real client-
# side pages that call the /api/* routes above; /login is the plain two-step
# server-rendered form that gets a browser a session cookie in the first
# place. No mockup covered /login, so it follows ui.py's existing onboarding-
# single-page style (fetch() against /auth/otp/request and /auth/otp/verify
# below, which also back main.py's own JSON API for non-browser callers) -
# the address bar never changes between the phone and code steps.
# --------------------------------------------------------------------------
@router.get("/login", response_class=HTMLResponse, response_model=None)
async def login_page(request: Request) -> RedirectResponse | str:
    # The real bug behind "I have to log in again every time I visit" -
    # the session cookie was valid the whole time (verified directly:
    # correct max-age, secure/httponly/samesite, JWT encode/decode all
    # fine), but this route rendered the phone-entry form unconditionally
    # regardless of an already-valid session, so arriving here fresh (the
    # root domain, a bookmark, a new tab) always looked like being signed
    # out even when signed in. Now skips straight past the form instead.
    if await get_signed_in_user_or_none(request) is not None:
        return RedirectResponse("/workspace")
    # Owner, 2026-12-16: the first page is always the chat - free messages,
    # and signing up (the WhatsApp code) happens inside it. So a visitor sent
    # here (a bookmark, an expired session, a signed-in page) lands on the chat.
    if user_front.available():
        return RedirectResponse("/")
    # Without the chat build: the WhatsApp code form, never Google (whatever GOOGLE_SIGNIN_MODE says).
    return app_ui.render_login_page(google=False)


@router.get("/settings", response_model=None)
async def settings_page(request: Request) -> Response:
    """Checked server-side, not just by app_ui.py's client-side loadMe()
    401-redirect - that alone would still hand the full page shell to an
    unauthenticated request. No session cookie means straight to /login
    before any app HTML ever renders. With the user app built, its page.
    """
    if (new := await user_front.page(request, "settings")) is not None:
        return new
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    return HTMLResponse(app_ui.render_settings_page())


@router.get("/workspace", response_model=None)
async def workspace_page(request: Request) -> RedirectResponse | HTMLResponse:
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    if user_front.available():
        return RedirectResponse("/")        # the user app's home replaced the workspace
    return HTMLResponse(app_ui.render_workspace_page())


@router.get("/circle", response_model=None)
async def circle_page(request: Request) -> Response:
    if (new := await user_front.page(request, "circle")) is not None:
        return new
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    return HTMLResponse(app_ui.render_circle_page())


@router.get("/invite", response_model=None)
async def invite_page(request: Request) -> RedirectResponse | HTMLResponse:
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    return HTMLResponse(app_ui.render_invite_page())


@router.get("/usage", response_model=None)
async def usage_page(request: Request) -> RedirectResponse | HTMLResponse:
    # Moved into the new app's settings (owner, 2026-12-31); old links and the old pages' menu land there.
    if user_front.available():
        return RedirectResponse("/settings/usage")
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    return HTMLResponse(app_ui.render_usage_page())
