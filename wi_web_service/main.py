"""Wi Web Service - Google sign-in and read-only Gmail/Calendar consent."""
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import List, Optional

from fastapi import BackgroundTasks, FastAPI, Form, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from llm_gateway.api_docs import api_docs_kwargs
from llm_gateway.build_info import build_commit
from llm_gateway.observability import init_error_tracking
from llm_gateway.telemetry import init_telemetry, instrument_app
from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import User
from wi_common.db.schema_guard import ensure_code_matches_database
from wi_common.db.session import db_manager
from wi_common.security.service_auth import install_http_hardening
from wi_common.security.whatsapp_signing import expires_at as whatsapp_token_expires_at
from wi_common.security.whatsapp_signing import verify_token as verify_whatsapp_token
from wi_common.utils.logging import configure_logging
from wi_common.utils.phone import find_user_by_phone, normalize_phone_number

from . import app_ui, ui, user_front
from .api.chat import router as chat_router
from .api.circle import router as circle_router
from .api.google_connected import notify_google_connected, register_gmail_watch
from .api.invite import router as invite_router
from .api.ops import router as ops_router
from .api.settings import router as settings_router
from .api.usage import router as usage_router
from .api.waitlist import router as waitlist_router
from .api.whatsapp_number import router as whatsapp_number_router
from .api.workspace import router as workspace_router
from .auth import expert_signin, google_signin, guest, invites, oauth, otp, rate_limit, store, swiggy_oauth
from .auth.expert_signin import router as expert_signin_router
from .auth.google_signin import router as google_signin_router
from .auth.merge import merge_accounts
from .auth.oauth import AVAILABLE_SOURCES
from .auth.session import (
    CurrentUser,
    clear_session_cookie,
    get_signed_in_user_or_none,
    issue_session_cookie,
    revoke_sessions,
)
from .config import get_settings
from .csp import StrictCSPMiddleware
from .expert import router as expert_router
from .expert_front import router as expert_front_router
from .expert_gate import close_client as close_expert_gate_client
from .expert_gate import install_gate as install_expert_gate
from .expert_gate.links import router as expert_chat_links_router

configure_logging("wi-web-service")
init_error_tracking("wi-web-service")  # Sentry - off until SENTRY_DSN is set
init_telemetry("wi-web-service")  # OpenTelemetry - export off until OTEL_EXPORTER_OTLP_ENDPOINT is set
logger = logging.getLogger("wi_web_service")


# The Claude connector (mcp_connector/): its own host, off unless MCP_ENABLED.
_mcp_server = None
if get_settings().mcp.enabled:
    from .mcp_connector.server import build_app as build_mcp_app

    _mcp_server, _mcp_app = build_mcp_app()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    await ensure_code_matches_database("wi-web-service")
    try:
        if _mcp_server is None:
            yield
            return
        async with _mcp_server.session_manager.run():
            yield
    finally:
        await close_expert_gate_client()


app = FastAPI(
    title="Wi Web Service",
    description="Google sign-in, read-only Gmail/Calendar consent, ingestion triggers",
    version="0.1.0",
    lifespan=lifespan,
    **api_docs_kwargs(),  # /docs, /redoc, /openapi.json: development only
)

# CORS only for CORS_ALLOWED_ORIGINS (getwi.app), never "*" with
# credentials, and security headers on every response. The CSP itself comes
# from StrictCSPMiddleware (csp.py): scripts only with a per-response nonce,
# no 'unsafe-inline'.
install_http_hardening(app, browser_facing=True)
instrument_app(app)  # request spans, HTTP metrics, X-Request-ID
app.add_middleware(StrictCSPMiddleware)

# Per-IP limit on every endpoint reachable without signing in (login, OTP,
# waitlist, the OAuth callback): blunts credential stuffing and form spam.
# The per-phone OTP limits in auth/otp.py still apply on top of this.
_PUBLIC_PREFIXES = ("/auth/", "/api/waitlist", "/waitlist", "/connect/", "/expert/",
                    # the short chat links (expert_gate/links.py): they sign a user in
                    "/c/",
                    # the Claude connector's sign-in and OAuth endpoints (MCP_PUBLIC_URL's host)
                    "/consent", "/register", "/token", "/authorize")
PUBLIC_REQUESTS_PER_MINUTE = 30


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")


@app.middleware("http")
async def _limit_public_endpoints(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    if request.url.path.startswith(_PUBLIC_PREFIXES):
        key = f"ip:{_client_ip(request)}"
        if not await rate_limit.check_and_increment(key, PUBLIC_REQUESTS_PER_MINUTE, 60):
            return JSONResponse(status_code=429, content={"detail": "Too many requests. Please wait a minute."})
    return await call_next(request)


@app.exception_handler(Exception)
async def log_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    """FastAPI's default behavior for an uncaught exception is to log a
    plain traceback and return a bare 500 - fine for debugging locally, but
    in production that traceback only reaches `railway logs`, unstructured
    and easy to miss (this is how the users.whatsapp_number column-drop
    broke wi-super-root's WhatsApp webhook without anyone noticing until a
    real user reported it). Logging it explicitly here puts it through the
    same structured JSON format as everything else.
    """
    logger.error(
        "unhandled exception", exc_info=exc,
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


app.include_router(settings_router)
app.include_router(workspace_router)
app.include_router(circle_router)
app.include_router(invite_router)
app.include_router(usage_router)
app.include_router(chat_router)
app.include_router(whatsapp_number_router)
app.include_router(waitlist_router)
app.include_router(google_signin_router)
app.include_router(expert_signin_router)  # public config; the Google round trip is V01's
app.include_router(ops_router)
app.include_router(expert_router)
app.include_router(expert_chat_links_router)  # GET /c/{token}: the session is issued here, the link is wi-expert's
app.include_router(expert_front_router)
# The expert gate: every expert route goes to wi-expert (wi_expert/README.md).
# Its routes go first, ahead of every router above and of the /experts
# front's catch-all.
install_expert_gate(app)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
if _mcp_server is not None:
    # The connector's own paths on its host (MCP_PUBLIC_URL) go to it, first;
    # every other path there is the web app as before.
    from .mcp_connector.server import ConnectorPaths

    app.router.routes.insert(0, ConnectorPaths(get_settings().mcp.host, _mcp_app))

STATE_COOKIE = "oauth_state"
SOURCES_COOKIE = "oauth_sources"
PKCE_VERIFIER_COOKIE = "oauth_pkce_verifier"
# Set once a phone number is collected (POST /onboarding/start) and read
# again at /auth/callback so Google gets attached to that same identity -
# same short-lived, httponly pattern as the OAuth cookies above, just
# living slightly longer since it's set one step earlier in the flow.
ONBOARDING_USER_ID_COOKIE = "wi_onboarding_user_id"

SWIGGY_STATE_COOKIE = "swiggy_oauth_state"
SWIGGY_PKCE_VERIFIER_COOKIE = "swiggy_oauth_pkce_verifier"
SWIGGY_USER_ID_COOKIE = "swiggy_oauth_user_id"


@app.get("/health", response_model=None)
async def health_check() -> dict[str, str]:
    return {"status": "healthy", "service": "wi-web-service", "commit": build_commit()}


@app.get("/", response_model=None)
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


def _redirect_to_google_consent(
    sources: str, onboarding_user_id: uuid.UUID
) -> RedirectResponse:
    """Two callers: /api/connectors/google/connect (an already-signed-in
    user connecting/reconnecting from /workspace, onboarding_user_id =
    the real session user) and POST /connect/whatsapp (a WhatsApp-first
    onboarding user who has no session yet at all - onboarding_user_id
    comes from the consumed connect token instead, see that route's own
    docstring). Either way, this function itself stays session-agnostic -
    it only ever needs a user_id, never CurrentUser directly.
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
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, secure=True, samesite="lax")
    response.set_cookie(SOURCES_COOKIE, sources, max_age=600, httponly=True, secure=True, samesite="lax")
    response.set_cookie(PKCE_VERIFIER_COOKIE, code_verifier, max_age=600, httponly=True, secure=True, samesite="lax")
    response.set_cookie(
        ONBOARDING_USER_ID_COOKIE, str(onboarding_user_id),
        max_age=600, httponly=True, secure=True, samesite="lax",
    )
    return response


async def _use_link_token(purpose: str, token: str) -> uuid.UUID | None:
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


@app.get("/connect/whatsapp", response_class=HTMLResponse, response_model=None)
async def connect_from_whatsapp_page() -> HTMLResponse:
    """A signed link minted by wi_super_root (wi_common.security.
    whatsapp_signing) and sent over WhatsApp as /connect/whatsapp#<token>.
    The token never reaches this server on a GET - it is in the #fragment
    (CASA 2.1.1). The page only shows a Continue button that POSTs it, so a
    WhatsApp link preview or a browser prefetch can't spend it."""
    return HTMLResponse(ui.render_continue_page(
        "/connect/whatsapp", "Connect Google to Wi",
        "Continue to sign in and choose what Wi can read.", _EXPIRED_CONNECT_LINK,
    ))


_EXPIRED_CONNECT_LINK = "This link has expired or was already used - message Wi on WhatsApp again for a new one."


@app.post("/connect/whatsapp", response_class=HTMLResponse, response_model=None)
async def connect_from_whatsapp(token: str = Form(...)) -> HTMLResponse | RedirectResponse:
    """Uses the link once: issues a session for that user with no OTP step
    (Meta already proved phone ownership by delivering the message), then
    goes straight into the Google consent flow."""
    user_id = await _use_link_token("connect", token)
    if user_id is None:
        return HTMLResponse(ui.render_error_page(_EXPIRED_CONNECT_LINK), status_code=400)
    redirect_response = _redirect_to_google_consent(",".join(AVAILABLE_SOURCES), onboarding_user_id=user_id)
    redirect_response.status_code = 303          # POST -> GET at Google
    # Must set the session cookie on THIS SAME response object - setting
    # it on a different Response instance gets silently dropped.
    issue_session_cookie(redirect_response, user_id)
    return redirect_response


@app.get("/connect/google", response_class=HTMLResponse, response_model=None)
async def google_consent_disclosure(
    request: Request,
    sources: str = Query(default=",".join(AVAILABLE_SOURCES), max_length=64, pattern="^[a-z]+(,[a-z]+)*$"),
    user: User = CurrentUser,
) -> str:
    """Wi's own in-context disclosure, shown before Google's own consent
    screen - Google requires this: a privacy-policy link alone isn't
    sufficient disclosure, and leaving Google's dialog isn't the same as
    having been shown what's being requested and why. See
    /api/connectors/google/connect for the redirect this leads to once the
    user continues.
    """
    return app_ui.render_google_consent_page(sources)


@app.get("/api/connectors/google/connect", response_model=None)
async def connect_google_from_workspace(
    request: Request,
    sources: str = Query(default=",".join(AVAILABLE_SOURCES), max_length=64, pattern="^[a-z]+(,[a-z]+)*$"),
    user: User = CurrentUser,
) -> RedirectResponse:
    """Redirects to Google's consent screen, forcing the resulting
    connection onto this session's real user - `sources` is a
    comma-separated subset of gmail/calendar (e.g. "gmail" to connect only
    email). Requesting only read-only scopes is enforced by
    GoogleOAuthManager.SCOPES - there is no write scope to opt into here.
    Reached only after /connect/google's disclosure, not linked to directly.
    """
    return _redirect_to_google_consent(sources, onboarding_user_id=user.id)


@app.get("/auth/callback", response_class=HTMLResponse, response_model=None)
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
        return HTMLResponse(ui.render_error_page(f"Google returned an error: {error}"), status_code=400)
    if not code or not state:
        return HTMLResponse(ui.render_error_page("Missing code or state"), status_code=400)

    expected_state = request.cookies.get(STATE_COOKIE)
    if not expected_state or state != expected_state:
        return HTMLResponse(ui.render_error_page("Invalid or expired OAuth state"), status_code=400)

    sources_raw = request.cookies.get(SOURCES_COOKIE, ",".join(AVAILABLE_SOURCES))
    sources: list[str] = [s.strip() for s in sources_raw.split(",") if s.strip()]
    code_verifier = request.cookies.get(PKCE_VERIFIER_COOKIE)

    onboarding_user_id_raw = request.cookies.get(ONBOARDING_USER_ID_COOKIE)
    onboarding_user_id = uuid.UUID(onboarding_user_id_raw) if onboarding_user_id_raw else None

    settings = get_data_access_settings()
    try:
        connection, is_new = await oauth.complete_connection(
            code, settings.google.redirect_uri, sources, code_verifier, onboarding_user_id
        )
    except ValueError as error:
        return HTMLResponse(ui.render_error_page(str(error)), status_code=400)

    # Lets a WhatsApp-first user come back to a normal WhatsApp reply
    # instead of a dead-end webpage - see api/google_connected.py's
    # notify_google_connected docstring. Every successful connection
    # (new or reconnect). Backgrounded so it never holds up this redirect.
    background_tasks.add_task(notify_google_connected, str(connection.user_id))

    # Gmail push is the only ingestion path: registering the watch is what
    # starts it, and on a first connect it also queues the initial
    # catch-up sync (last INGESTION_GMAIL_CATCHUP_DAYS). Every connect,
    # new or reconnect - watch() is idempotent. Backgrounded, best-effort.
    if "gmail" in sources:
        background_tasks.add_task(register_gmail_watch, str(connection.user_id))

    # The only caller (GET /api/connectors/google/connect) always requires
    # a session, so this is normally true - the one gap is the session
    # cookie expiring during the round trip to Google and back, in which
    # case there's nowhere useful to land but /login.
    if await get_signed_in_user_or_none(request) is not None:
        # Back to the chat, which runs the request that was waiting for
        # Google (owner, 2026-12-16; api/chat.py /replay).
        return RedirectResponse("/?connected=google" if user_front.available() else "/workspace", status_code=303)
    return RedirectResponse("/login", status_code=303)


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


@app.get("/connect/swiggy", response_class=HTMLResponse, response_model=None)
async def connect_swiggy_page() -> HTMLResponse:
    """Same as GET /connect/whatsapp, for connecting Swiggy."""
    return HTMLResponse(ui.render_continue_page(
        "/connect/swiggy", "Connect Swiggy to Wi", "Continue to sign in to Swiggy.", _EXPIRED_SWIGGY_LINK,
    ))


@app.post("/connect/swiggy", response_class=HTMLResponse, response_model=None)
async def connect_swiggy_from_whatsapp(token: str = Form(...)) -> HTMLResponse | RedirectResponse:
    user_id = await _use_link_token("connect_swiggy", token)
    if user_id is None:
        return HTMLResponse(ui.render_error_page(_EXPIRED_SWIGGY_LINK), status_code=400)
    redirect_response = _redirect_to_swiggy_consent(user_id)
    redirect_response.status_code = 303
    issue_session_cookie(redirect_response, user_id)
    return redirect_response


@app.get("/api/connectors/swiggy/connect", response_model=None)
async def connect_swiggy_from_workspace(request: Request, user: User = CurrentUser) -> RedirectResponse:
    """Redirects to Swiggy's consent screen for the signed-in session user."""
    return _redirect_to_swiggy_consent(user.id)


@app.get("/auth/swiggy/callback", response_class=HTMLResponse, response_model=None)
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


async def _check_signup_allowed(phone_number: str, invite_code: str | None) -> None:
    """Raises HTTPException(403) if this is a brand-new phone number that
    isn't allowed to create an account (cap full, invite invalid) - a no-op
    for a number that already has one, since returning users always skip
    the cap/invite check. Shared between /auth/otp/request (fail fast,
    before wasting a real send) and /auth/otp/verify (the actual gate).
    """
    phone = normalize_phone_number(phone_number)
    async with db_manager.session() as session:
        if await find_user_by_phone(session, phone) is not None:
            return
        try:
            await invites.resolve_inviter(session, phone, invite_code)
        except invites.SignupNotAllowed as error:
            raise HTTPException(status_code=403, detail=str(error)) from error


class OTPRequestBody(BaseModel):
    phone_number: str
    invite_code: str | None = None


@app.post("/auth/otp/request", response_model=None)
async def request_otp(body: OTPRequestBody, request: Request) -> dict[str, str]:
    """Always returns the same generic response regardless of whether this
    phone number belongs to an existing account - this IS the login
    mechanism (find_or_create happens on verify, not here), so there's
    nothing to hide by varying the response, but keeping it uniform is
    still the safer default if that ever changes.
    """
    try:
        await _check_signup_allowed(body.phone_number, body.invite_code)
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Please enter a valid phone number.") from error

    try:
        await otp.generate_and_send_otp(body.phone_number)
    except otp.OTPRateLimited as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except otp.OTPSendFailed as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Please enter a valid phone number.") from error
    # Real WhatsApp delivery now (see otp.py's module docstring) - no code
    # in the response anymore, that would defeat the entire point of OTP.
    return {"status": "sent"}


class OTPVerifyBody(BaseModel):
    phone_number: str
    code: str
    invite_code: str | None = None


@app.post("/auth/otp/verify", response_model=None)
async def verify_otp_and_login(body: OTPVerifyBody, request: Request, response: Response) -> dict[str, str | None]:
    try:
        await otp.verify_otp(body.phone_number, body.code)
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Please enter a valid phone number.") from error
    except otp.OTPRateLimited as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except otp.OTPInvalid as error:
        raise HTTPException(status_code=401, detail=str(error)) from error

    phone = normalize_phone_number(body.phone_number)
    # A visitor's free chat (auth/guest.py) carries over into the account.
    visitor = await guest.guest_or_none(request)
    async with db_manager.session() as session:
        invited_by_id = None
        if await find_user_by_phone(session, phone) is None:
            try:
                invited_by_id = await invites.resolve_inviter(session, phone, body.invite_code)
            except invites.SignupNotAllowed as error:
                raise HTTPException(status_code=403, detail=str(error)) from error
        user, fold = await guest.adopt_or_merge(session, visitor, phone, invited_by_id)
        user.last_login_at = datetime.now(UTC)
        user_id = user.id
        name = user.name
        await session.commit()
    if fold is not None:
        await merge_accounts(fold, user_id)   # the guest's messages join the number's account
    logger.info("signed in with whatsapp code", extra={"user_id": str(user_id), "from_guest": visitor is not None})

    if visitor is not None:
        guest.clear_guest_cookie(response)
    issue_session_cookie(response, user_id)
    return {"status": "signed_in", "name": name}


@app.post("/auth/logout", response_model=None)
async def logout(request: Request, response: Response) -> dict[str, str]:
    await revoke_sessions(request)
    clear_session_cookie(response)
    return {"status": "signed_out"}


# --------------------------------------------------------------------------
# Signed-in app pages (app_ui.py) - /settings and /workspace are real client-
# side pages that call the /api/* routes above; /login is the plain two-step
# server-rendered form that gets a browser a session cookie in the first
# place. No mockup covered /login, so it follows ui.py's existing onboarding-
# single-page style (fetch() against /auth/otp/request and /auth/otp/verify
# below, which also back main.py's own JSON API for non-browser callers) -
# the address bar never changes between the phone and code steps.
# --------------------------------------------------------------------------
@app.get("/login", response_class=HTMLResponse, response_model=None)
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


@app.get("/settings", response_model=None)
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


@app.get("/workspace", response_model=None)
async def workspace_page(request: Request) -> RedirectResponse | HTMLResponse:
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    if user_front.available():
        return RedirectResponse("/")        # the user app's home replaced the workspace
    return HTMLResponse(app_ui.render_workspace_page())


@app.get("/circle", response_model=None)
async def circle_page(request: Request) -> Response:
    if (new := await user_front.page(request, "circle")) is not None:
        return new
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    return HTMLResponse(app_ui.render_circle_page())


@app.get("/invite", response_model=None)
async def invite_page(request: Request) -> RedirectResponse | HTMLResponse:
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    return HTMLResponse(app_ui.render_invite_page())


@app.get("/usage", response_model=None)
async def usage_page(request: Request) -> RedirectResponse | HTMLResponse:
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    return HTMLResponse(app_ui.render_usage_page())


# Last: the user app's static files (/_next/..., page data). After every
# other route, so it can never shadow one (user_front.py).
app.include_router(user_front.router)
app.include_router(user_front.catch_all)


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "wi_web_service.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=settings.app.env == "development",
    )
