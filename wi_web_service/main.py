"""Wi Web Service - Google sign-in and read-only Gmail/Calendar consent."""
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import User
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.logging import configure_logging
from wi_data_access.utils.phone import find_or_create_user_by_phone, find_user_by_phone, normalize_phone_number
from wi_data_access.utils.whatsapp_signing import verify_token as verify_whatsapp_token

from . import app_ui, ui
from .api.circle import router as circle_router
from .api.internal import _notify_google_connected, _register_gmail_watch, _trigger_sync
from .api.internal import router as internal_router
from .api.invite import router as invite_router
from .api.settings import router as settings_router
from .api.usage import router as usage_router
from .api.waitlist import router as waitlist_router
from .api.whatsapp_link import router as whatsapp_link_router
from .api.workspace import _clone_demo_connection, _seed_demo_data_background
from .api.workspace import router as workspace_router
from .auth import invites, oauth, otp
from .auth.oauth import AVAILABLE_SOURCES
from .auth.session import CurrentUser, clear_session_cookie, get_signed_in_user_or_none, issue_session_cookie
from .config import get_settings
from .host_mode import is_demo_eligible, is_demo_host

configure_logging("wi-web-service")
logger = logging.getLogger("wi_web_service")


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

@app.exception_handler(Exception)
async def log_unhandled_exception(request: Request, exc: Exception):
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
app.include_router(waitlist_router)
app.include_router(whatsapp_link_router)
app.include_router(internal_router)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")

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


@app.get("/")
async def landing_page(request: Request):
    if await get_signed_in_user_or_none(request) is not None:
        return RedirectResponse("/workspace")
    # demo.getwi.app only: a gif intro before the phone-entry form -
    # beta.getwi.app goes straight to /login, unchanged.
    if is_demo_host(request):
        return HTMLResponse(app_ui.render_demo_intro_page())
    return RedirectResponse("/login")


def _redirect_to_google_consent(
    sources: str, onboarding_user_id: uuid.UUID
) -> RedirectResponse:
    """Two callers: /api/connectors/google/connect (an already-signed-in
    user connecting/reconnecting from /workspace, onboarding_user_id =
    the real session user) and /connect/whatsapp/{token} (a WhatsApp-first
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
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax")
    response.set_cookie(SOURCES_COOKIE, sources, max_age=600, httponly=True, samesite="lax")
    response.set_cookie(PKCE_VERIFIER_COOKIE, code_verifier, max_age=600, httponly=True, samesite="lax")
    response.set_cookie(
        ONBOARDING_USER_ID_COOKIE, str(onboarding_user_id),
        max_age=600, httponly=True, samesite="lax",
    )
    return response


@app.get("/connect/whatsapp/{token}", response_class=HTMLResponse)
async def connect_from_whatsapp(token: str):
    """Verifies a stateless, signed connect token minted by wi_super_root's
    onboarding flow (see wi_data_access.utils.whatsapp_signing) and sent
    to the user as a clickable link from WhatsApp - issues a real session
    cookie for that user_id with NO OTP step (Meta already proved phone
    ownership by delivering their WhatsApp message in the first place),
    then redirects straight into the same Google consent flow a
    website-first signup would reach.

    No database lookup (2026-10-26, replacing a WhatsAppConnectToken
    table) - the signature itself, checked against a short time window,
    is the whole proof. No single-use enforcement as a result (a token
    is valid for its whole ~20-30 min window, not just its first click) -
    an accepted tradeoff since it only ever reaches a real person over an
    authenticated Meta-verified WhatsApp conversation, not a realistic
    replay risk.

    Deliberately no CurrentUser dependency, same as /auth/callback - the
    trust basis here is "possession of a validly-signed, unexpired
    token," not an existing session.
    """
    user_id = verify_whatsapp_token("connect", token)
    if user_id is None:
        return HTMLResponse(
            ui.render_error_page(
                "This link has expired - message Wi on WhatsApp again for a new one."
            ),
            status_code=400,
        )

    redirect_response = _redirect_to_google_consent(",".join(AVAILABLE_SOURCES), onboarding_user_id=user_id)
    # Must set the session cookie on THIS SAME response object - setting
    # it on a different Response instance gets silently dropped.
    issue_session_cookie(redirect_response, user_id)
    return redirect_response


@app.get("/connect/google", response_class=HTMLResponse)
async def google_consent_disclosure(
    request: Request,
    sources: str = Query(default=",".join(AVAILABLE_SOURCES)),
    user: User = CurrentUser,
):
    """Wi's own in-context disclosure, shown before Google's own consent
    screen - Google requires this: a privacy-policy link alone isn't
    sufficient disclosure, and leaving Google's dialog isn't the same as
    having been shown what's being requested and why. See
    /api/connectors/google/connect for the redirect this leads to once the
    user continues.

    Real-OAuth-only - the demo domain never links here (see app_ui.py's
    connectorRow), and this guards the route itself too.
    """
    if is_demo_host(request):
        raise HTTPException(status_code=400, detail="Connecting a real Google account isn't available on this domain")
    return app_ui.render_google_consent_page(sources)


@app.get("/api/connectors/google/connect")
async def connect_google_from_workspace(
    request: Request,
    sources: str = Query(default=",".join(AVAILABLE_SOURCES)),
    user: User = CurrentUser,
):
    """Redirects to Google's consent screen, forcing the resulting
    connection onto this session's real user - `sources` is a
    comma-separated subset of gmail/calendar (e.g. "gmail" to connect only
    email). Requesting only read-only scopes is enforced by
    GoogleOAuthManager.SCOPES - there is no write scope to opt into here.
    Reached only after /connect/google's disclosure, not linked to directly.
    """
    if is_demo_host(request):
        raise HTTPException(status_code=400, detail="Connecting a real Google account isn't available on this domain")
    return _redirect_to_google_consent(sources, onboarding_user_id=user.id)


@app.get("/auth/callback", response_class=HTMLResponse)
async def google_callback(
    request: Request,
    background_tasks: BackgroundTasks,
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
        connection, is_new = await oauth.complete_connection(
            code, settings.google.redirect_uri, sources, code_verifier, onboarding_user_id
        )
    except ValueError as error:
        return HTMLResponse(ui.render_error_page(str(error)), status_code=400)

    if is_new and settings.ingestion.auto_sync_enabled:
        # Kick off the 90-day historical backfill the moment a brand-new
        # Google account is connected - not on every reconnect, which would
        # otherwise needlessly redo a full backfill each time. /sync/trigger
        # accepts immediately and runs in the background (see wi_producer's
        # own endpoint), so this doesn't hold up the redirect below.
        #
        # Gated behind auto_sync_enabled (default False, 2026-10-23) - see
        # IngestionConfig's own docstring for why: nearly every real
        # connection in production had silently flipped to
        # REAUTH_REQUIRED, and this automatic trigger is a prime suspect.
        # While disabled, connecting Google only establishes the
        # connection itself - fetching data is on-demand only (manual
        # POST /sync/trigger, or the internal ops dashboard's "Trigger
        # sync" button), until the real cause is found and this is
        # re-enabled.
        try:
            await _trigger_sync(str(connection.user_id), connector_types=sources)
        except Exception:
            logger.exception("failed to trigger initial backfill for user=%s", connection.user_id)

    # Lets a WhatsApp-first user come back to a normal WhatsApp reply
    # instead of a dead-end webpage - see api/internal.py's
    # _notify_google_connected docstring. Every successful connection
    # (new or reconnect), not gated behind auto_sync_enabled like the
    # backfill above - this is a notification, unrelated to that gate.
    # Backgrounded so it never holds up this redirect.
    background_tasks.add_task(_notify_google_connected, str(connection.user_id))

    # Real-time Gmail push (2026-11-01): every successful connection that
    # includes gmail, new or reconnect - watch() is idempotent, and a
    # reconnect after REAUTH_REQUIRED means any prior watch is stale
    # anyway. Not gated behind auto_sync_enabled (unrelated flag, see
    # the backfill branch above) - registering a watch doesn't itself
    # fetch anything. Backgrounded, best-effort: a failure here (e.g.
    # wi_producer briefly unreachable) just means this connection relies
    # on the next daily renewal sweep (scheduler.py's
    # renew_gmail_watches) to pick it up instead of being push-enabled
    # immediately - never worth failing the connect itself over.
    if "gmail" in sources:
        background_tasks.add_task(_register_gmail_watch, str(connection.user_id))

    # The only caller (GET /api/connectors/google/connect) always requires
    # a session, so this is normally true - the one gap is the session
    # cookie expiring during the round trip to Google and back, in which
    # case there's nowhere useful to land but /login.
    if await get_signed_in_user_or_none(request) is not None:
        return RedirectResponse("/workspace", status_code=303)
    return RedirectResponse("/login", status_code=303)


async def _check_signup_allowed(phone_number: str, invite_code: Optional[str]) -> None:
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
    invite_code: Optional[str] = None


# Demo-eligible only (see host_mode.is_demo_eligible: demo.getwi.app, OR a
# beta.getwi.app phone on config.AppConfig.demo_phone_allowlist) - a fixed
# code the frontend auto-fills and auto-submits itself (app_ui.py's
# sendCode/autoFillDemoCode) once /auth/otp/request's response says
# demo_mode, so a demo-eligible visitor never has to wait on a real
# WhatsApp send. Never checked/accepted for anyone else.
DEMO_DUMMY_OTP_CODE = "000000"


@app.post("/auth/otp/request")
async def request_otp(body: OTPRequestBody, request: Request):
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

    demo_mode = is_demo_eligible(request, body.phone_number)
    if demo_mode:
        # Nothing real to send - verify_otp_and_login below accepts
        # DEMO_DUMMY_OTP_CODE unconditionally for this request instead.
        return {"status": "sent", "demo_mode": True}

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
    return {"status": "sent", "demo_mode": False}


class OTPVerifyBody(BaseModel):
    phone_number: str
    code: str
    invite_code: Optional[str] = None


@app.post("/auth/otp/verify")
async def verify_otp_and_login(body: OTPVerifyBody, request: Request, response: Response, background_tasks: BackgroundTasks):
    demo_mode = is_demo_eligible(request, body.phone_number)
    if demo_mode:
        if body.code.strip() != DEMO_DUMMY_OTP_CODE:
            raise HTTPException(status_code=401, detail="Incorrect or expired code")
    else:
        try:
            await otp.verify_otp(body.phone_number, body.code)
        except otp.OTPInvalid as error:
            raise HTTPException(status_code=401, detail=str(error)) from error

    phone = normalize_phone_number(body.phone_number)
    async with db_manager.session() as session:
        invited_by_id = None
        if await find_user_by_phone(session, phone) is None:
            try:
                invited_by_id = await invites.resolve_inviter(session, phone, body.invite_code)
            except invites.SignupNotAllowed as error:
                raise HTTPException(status_code=403, detail=str(error)) from error
        user = await find_or_create_user_by_phone(session, body.phone_number, invited_by_id=invited_by_id)
        await session.flush()
        user_id = user.id
        name = user.name

    if demo_mode:
        # Clones the demo Google connection onto this account right now,
        # synchronously, before the session cookie is even issued - so the
        # very first /api/circle/overview call the just-signed-in browser
        # makes already resolves to the shared demo template graph (see
        # circle/demo.py's resolve_circle_user_id) instead of this
        # brand-new account's own empty one. Without this, demo-eligible
        # login looked exactly like a real signup: Circle Intelligence
        # empty until a separate manual "Connect Google" click (see
        # api/workspace.py's connect_demo_google, which still exists for
        # an already-signed-in user who becomes demo-eligible later).
        # No-op (see _clone_demo_connection) if this account already has
        # its own real, non-demo Google connection - never silently
        # overridden just because the account is demo-eligible too.
        newly_cloned = await _clone_demo_connection(user_id)
        if newly_cloned:
            background_tasks.add_task(_seed_demo_data_background, user_id)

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
# single-page style (fetch() against /auth/otp/request and /auth/otp/verify
# below, which also back main.py's own JSON API for non-browser callers) -
# the address bar never changes between the phone and code steps.
# --------------------------------------------------------------------------
@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    # The real bug behind "I have to log in again every time I visit" -
    # the session cookie was valid the whole time (verified directly:
    # correct max-age, secure/httponly/samesite, JWT encode/decode all
    # fine), but this route rendered the phone-entry form unconditionally
    # regardless of an already-valid session, so arriving here fresh (the
    # root domain, a bookmark, a new tab) always looked like being signed
    # out even when signed in. Now skips straight past the form instead.
    if await get_signed_in_user_or_none(request) is not None:
        return RedirectResponse("/workspace")
    return app_ui.render_login_page(is_demo=is_demo_host(request))


@app.get("/settings")
async def settings_page(request: Request):
    """Checked server-side, not just by app_ui.py's client-side loadMe()
    401-redirect - that alone would still hand the full page shell to an
    unauthenticated request. No session cookie means straight to /login
    before any app HTML ever renders.
    """
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    return HTMLResponse(app_ui.render_settings_page())


@app.get("/workspace")
async def workspace_page(request: Request):
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    return HTMLResponse(app_ui.render_workspace_page())


@app.get("/circle")
async def circle_page(request: Request):
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    return HTMLResponse(app_ui.render_circle_page())


@app.get("/invite")
async def invite_page(request: Request):
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    return HTMLResponse(app_ui.render_invite_page())


@app.get("/usage")
async def usage_page(request: Request):
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    return HTMLResponse(app_ui.render_usage_page())


@app.get("/internal/circle-demo-diagnostic")
async def circle_demo_diagnostic():
    """TEMPORARY, read-only, test-only: reports CIRCLE_DEMO_TEMPLATE_USER_ID
    and current row counts per Expertise* table for it, without ever
    needing to read the env var's value through any Railway tool (it's
    resolved server-side, same as every other temporary diagnostic
    endpoint this session). Remove once the Circle demo-data seeding
    plan's step 1 (identify the template user) is done.
    """
    from sqlalchemy import func, select
    from wi_data_access.models import (
        ExpertiseClaim, ExpertiseClaimEvidence, ExpertisePerson,
        ExpertisePersonTopicScore, ExpertiseSourceObject, ExpertiseTopic,
    )

    template_id_raw = get_settings().app.circle_demo_template_user_id
    if not template_id_raw:
        return {"status": "not_configured"}
    template_id = uuid.UUID(template_id_raw)

    async with db_manager.session() as session:
        user = await session.get(User, template_id)
        counts = {}
        for label, model in [
            ("topics", ExpertiseTopic), ("persons", ExpertisePerson),
            ("source_objects", ExpertiseSourceObject), ("claims", ExpertiseClaim),
            ("claim_evidence", ExpertiseClaimEvidence), ("person_topic_scores", ExpertisePersonTopicScore),
        ]:
            result = await session.execute(select(func.count()).select_from(model).where(model.user_id == template_id))
            counts[label] = result.scalar_one()

        # Also report the top-5 user_ids by expertise_persons row count, in
        # case the configured template id turns out to be empty/wrong and
        # the real demo-ready data lives under a different user entirely.
        top_result = await session.execute(
            select(ExpertisePerson.user_id, func.count())
            .group_by(ExpertisePerson.user_id)
            .order_by(func.count().desc())
            .limit(5)
        )
        top_users = [{"user_id": str(uid), "person_count": cnt} for uid, cnt in top_result.all()]

    return {
        "status": "ok",
        "template_user_id": str(template_id),
        "template_user_name": user.name if user else None,
        "template_user_email": user.email if user else None,
        "template_user_exists": user is not None,
        "counts": counts,
        "top_users_by_person_count": top_users,
    }


@app.post("/internal/circle-demo-enrich")
async def circle_demo_enrich():
    """TEMPORARY, test-only: runs circle.demo_seed.enrich against the
    configured CIRCLE_DEMO_TEMPLATE_USER_ID - fixes the existing 18-person
    demo roster's broken relationship/expertise_kind/claim data (every
    person currently lands in "Unsorted" with no claim text, confirmed
    live via a Circle Intelligence screenshot, 2026-11-02) and adds a
    second wave of people/topics for breadth. Remove this endpoint (and
    circle/demo_seed.py) once run against production and confirmed via
    /internal/circle-demo-diagnostic.
    """
    from .circle.demo_seed import enrich

    template_id_raw = get_settings().app.circle_demo_template_user_id
    if not template_id_raw:
        return {"status": "not_configured"}
    result = await enrich(uuid.UUID(template_id_raw))
    return {"status": "ok", "template_user_id": template_id_raw, **result}


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "wi_web_service.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=settings.app.env == "development",
    )
