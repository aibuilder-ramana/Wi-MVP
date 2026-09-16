"""Wi Web Service - Google sign-in and read-only Gmail/Calendar consent."""
import uuid
from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import FastAPI, Form, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select

from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import GoogleConnection, GoogleConnectionStatus, User
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.phone import find_or_create_user_by_phone, normalize_phone_number

from . import app_ui, ui
from .api.settings import router as settings_router
from .api.workspace import router as workspace_router
from .auth import oauth, otp
from .auth.oauth import AVAILABLE_SOURCES
from .auth.session import clear_session_cookie, issue_session_cookie
from .config import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield


app = FastAPI(
    title="Wi Web Service",
    description="Google sign-in, read-only Gmail/Calendar consent, ingestion triggers",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(settings_router)
app.include_router(workspace_router)

STATE_COOKIE = "oauth_state"
SOURCES_COOKIE = "oauth_sources"
PKCE_VERIFIER_COOKIE = "oauth_pkce_verifier"
# Set once a phone number is collected (POST /onboarding/start) and read
# again at /auth/callback so Google gets attached to that same identity -
# same short-lived, httponly pattern as the OAuth cookies above, just
# living slightly longer since it's set one step earlier in the flow.
ONBOARDING_USER_ID_COOKIE = "wi_onboarding_user_id"


@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "wi-web-service"}


async def _has_active_google_connection(session, user_id: uuid.UUID) -> bool:
    result = await session.execute(
        select(GoogleConnection.id).where(
            GoogleConnection.user_id == user_id,
            GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
        )
    )
    return result.scalar_one_or_none() is not None


@app.get("/", response_class=HTMLResponse)
async def landing_page():
    return ui.render_phone_entry_page()


@app.post("/onboarding/start", response_class=HTMLResponse)
async def onboarding_start(phone_number: str = Form(...)):
    """Phone number first: find-or-create the user by it, then either send
    them to Google consent (nothing connected yet) or show they're already
    set up (an ACTIVE GoogleConnection already exists) - see module
    docstring in ui.py for the full flow this is one step of.
    """
    try:
        async with db_manager.session() as session:
            user = await find_or_create_user_by_phone(session, phone_number)
            await session.flush()
            user_id = user.id
            phone = user.phone_number
            already_connected = await _has_active_google_connection(session, user_id)
            email = user.email
    except ValueError as error:
        return HTMLResponse(ui.render_error_page(str(error)), status_code=400)

    if already_connected:
        return ui.render_already_connected_page(email or "", phone, get_settings().twilio.whatsapp_number)

    response = HTMLResponse(ui.render_connect_prompt_page(phone))
    response.set_cookie(
        ONBOARDING_USER_ID_COOKIE, str(user_id), max_age=1800, httponly=True, samesite="lax"
    )
    return response


@app.get("/auth/google/login")
async def google_login(sources: str = Query(default=",".join(AVAILABLE_SOURCES))):
    """Redirect to Google's consent screen for the requested sources.

    `sources` is a comma-separated subset of gmail/calendar (e.g. "gmail" to
    connect only email). Requesting only read-only scopes is enforced by
    GoogleOAuthManager.SCOPES - there is no write scope to opt into here.
    """
    requested = [s.strip() for s in sources.split(",") if s.strip()]
    settings = get_data_access_settings()
    state = oauth.generate_state()

    try:
        authorization_url, code_verifier = oauth.build_authorization_url(
            requested, settings.google.redirect_uri, state
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    response = RedirectResponse(authorization_url)
    # Short-lived, httponly: only used to verify the callback isn't a forged
    # request, never read by client-side JS. code_verifier is PKCE state -
    # Google requires it match what produced the code_challenge in this
    # same authorization_url, and the callback's Flow instance has no way
    # to know it otherwise (see GoogleOAuthManager.get_authorization_url).
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax")
    response.set_cookie(SOURCES_COOKIE, sources, max_age=600, httponly=True, samesite="lax")
    response.set_cookie(PKCE_VERIFIER_COOKIE, code_verifier, max_age=600, httponly=True, samesite="lax")
    return response


@app.get("/auth/callback", response_class=HTMLResponse)
async def google_callback(
    request: Request,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
):
    if error:
        return HTMLResponse(ui.render_error_page(f"Google returned an error: {error}"), status_code=400)
    if not code or not state:
        return HTMLResponse(ui.render_error_page("Missing code or state"), status_code=400)

    expected_state = request.cookies.get(STATE_COOKIE)
    if not expected_state or state != expected_state:
        return HTMLResponse(ui.render_error_page("Invalid or expired OAuth state"), status_code=400)

    sources_raw = request.cookies.get(SOURCES_COOKIE, ",".join(AVAILABLE_SOURCES))
    sources: List[str] = [s.strip() for s in sources_raw.split(",") if s.strip()]
    code_verifier = request.cookies.get(PKCE_VERIFIER_COOKIE)

    onboarding_user_id_raw = request.cookies.get(ONBOARDING_USER_ID_COOKIE)
    onboarding_user_id = uuid.UUID(onboarding_user_id_raw) if onboarding_user_id_raw else None

    settings = get_data_access_settings()
    try:
        connection = await oauth.complete_connection(
            code, settings.google.redirect_uri, sources, code_verifier, onboarding_user_id
        )
    except ValueError as error:
        return HTMLResponse(ui.render_error_page(str(error)), status_code=400)

    async with db_manager.session() as session:
        result = await session.execute(select(User).where(User.id == connection.user_id))
        user = result.scalar_one()
        phone = user.phone_number

    return ui.render_already_connected_page(
        connection.google_email, phone, get_settings().twilio.whatsapp_number
    )


class OTPRequestBody(BaseModel):
    phone_number: str


@app.post("/auth/otp/request")
async def request_otp(body: OTPRequestBody):
    """Always returns the same generic response regardless of whether this
    phone number belongs to an existing account - this IS the login
    mechanism (find_or_create happens on verify, not here), so there's
    nothing to hide by varying the response, but keeping it uniform is
    still the safer default if that ever changes.
    """
    try:
        await otp.generate_and_send_otp(body.phone_number)
    except otp.OTPRateLimited as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"status": "sent"}


class OTPVerifyBody(BaseModel):
    phone_number: str
    code: str


@app.post("/auth/otp/verify")
async def verify_otp_and_login(body: OTPVerifyBody, response: Response):
    try:
        await otp.verify_otp(body.phone_number, body.code)
    except otp.OTPInvalid as error:
        raise HTTPException(status_code=401, detail=str(error)) from error

    async with db_manager.session() as session:
        user = await find_or_create_user_by_phone(session, body.phone_number)
        await session.flush()
        user_id = user.id
        name = user.name

    issue_session_cookie(response, user_id)
    return {"status": "signed_in", "name": name}


@app.post("/auth/logout")
async def logout(response: Response):
    clear_session_cookie(response)
    return {"status": "signed_out"}


# --------------------------------------------------------------------------
# Signed-in app pages (app_ui.py) - /settings and /workspace are real client-
# side pages that call the /api/* routes above; /login is the plain two-step
# server-rendered form that gets a browser a session cookie in the first
# place. No mockup covered /login, so it follows ui.py's existing onboarding-
# form style rather than app_ui.py's JS-driven one.
# --------------------------------------------------------------------------
@app.get("/login", response_class=HTMLResponse)
async def login_page():
    return app_ui.render_login_phone_page()


@app.post("/login/request-code", response_class=HTMLResponse)
async def login_request_code(phone_number: str = Form(...)):
    try:
        await otp.generate_and_send_otp(phone_number)
    except otp.OTPRateLimited as error:
        return HTMLResponse(app_ui.render_login_phone_page(str(error)), status_code=429)
    except ValueError as error:
        return HTMLResponse(app_ui.render_login_phone_page(str(error)), status_code=400)
    return app_ui.render_login_code_page(phone_number)


@app.post("/login/verify-code", response_class=HTMLResponse)
async def login_verify_code(phone_number: str = Form(...), code: str = Form(...)):
    try:
        await otp.verify_otp(phone_number, code)
    except otp.OTPInvalid as error:
        return HTMLResponse(app_ui.render_login_code_page(phone_number, str(error)), status_code=401)

    async with db_manager.session() as session:
        user = await find_or_create_user_by_phone(session, phone_number)
        await session.flush()
        user_id = user.id

    response = RedirectResponse("/workspace", status_code=303)
    issue_session_cookie(response, user_id)
    return response


@app.get("/settings", response_class=HTMLResponse)
async def settings_page():
    """Auth is checked client-side (app_ui.py's loadMe() redirects to
    /login on a 401 from /api/me) rather than here - simpler than
    duplicating the session-cookie check for a page that renders the same
    shell regardless of who's signed in and fills in real data via fetch.
    """
    return app_ui.render_settings_page()


@app.get("/workspace", response_class=HTMLResponse)
async def workspace_page():
    return app_ui.render_workspace_page()


class LinkPhoneRequest(BaseModel):
    email: str
    phone_number: str


@app.post("/users/link-phone")
async def link_phone_api(request: LinkPhoneRequest):
    """Programmatic phone-linking for an existing (email-identified)
    account - kept for API callers; the HTML onboarding flow above no
    longer uses this, since it collects the phone number up front instead.
    """
    try:
        phone = normalize_phone_number(request.phone_number)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    async with db_manager.session() as session:
        result = await session.execute(select(User).where(User.email == request.email))
        user = result.scalar_one_or_none()
        if user is None:
            raise HTTPException(status_code=404, detail="No account with that email")
        user.phone_number = phone

    return {"status": "linked", "email": request.email, "phone_number": phone}


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "wi_web_service.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=settings.app.env == "development",
    )
