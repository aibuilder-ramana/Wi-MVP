"""The expert's Google Calendar connection (block C, G01).

    GET  /api/me/expert/calendar/google/connect   review, then Calendar consent
    GET  /auth/expert-calendar/callback     back from Google: link the account

This is its own flow, separate from the users' /connect/google and from the
expert's identity flow (/auth/expert-google/callback): it asks only for the
calendar scope, always returns to Calendar, and stores the chosen connection
on the expert (`experts.calendar_google_connection_id`). The shared Google review opens before consent. Never log codes, tokens or emails.
"""
import asyncio
import hmac
import logging
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.config import get_settings as get_common_settings
from wi_common.db.models import Expert, User
from wi_common.db.session import db_manager
from wi_common.google import connections
from wi_common.security.public_hosts import PUBLIC_HOST_HEADER, on_host

from ..auth import get_signed_in_user_or_none
from ..config import get_settings
from . import google

logger = logging.getLogger("wi_expert.expert_calendar.google_routes")

STATE_COOKIE = "expert_gcal_state"
VERIFIER_COOKIE = "expert_gcal_verifier"
CALLBACK_PATH = "/auth/expert-calendar"
COOKIE_MAX_AGE = 600
CALLBACK_FRONT = "/experts/calendar"

router = APIRouter(tags=["expert-calendar-google"])


def _require_enabled() -> None:
    app = get_settings().app
    if not (app.expert_calendar_enabled and app.expert_google_calendar_enabled):
        raise HTTPException(status_code=404, detail="Not Found")
    if not get_common_settings().feature_flags.google_connectors_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


def _callback_uri(request: Request) -> str:
    """On the domain the expert is using (the gate says which: askwi.ai or beta.getwi.app),
    so they come back where the flow's cookies are (public_hosts.py)."""
    return on_host(get_settings().app.public_link(f"{CALLBACK_PATH}/callback"),
                   request.headers.get(PUBLIC_HOST_HEADER))


async def _expert_of(session: AsyncSession, user: User) -> Expert | None:
    return (await session.execute(select(Expert).where(Expert.user_id == user.id))).scalar_one_or_none()


def _back(result: str) -> RedirectResponse:
    """303 to Calendar with ?google=<result>, clearing the OAuth cookies."""
    response = RedirectResponse(f"{CALLBACK_FRONT}?google={result}", status_code=303)
    for name in (STATE_COOKIE, VERIFIER_COOKIE):
        response.delete_cookie(name, path=CALLBACK_PATH, httponly=True, secure=True, samesite="lax")
    return response


@router.get("/api/me/expert/calendar/google/connect", response_model=None)
async def connect_start(request: Request, sources: Literal["calendar"] | None = None) -> Response:
    """A browser navigation from the front's Google Calendar screen, which
    shows Wi's disclosure first. Starts the OAuth flow with state and PKCE
    cookies scoped to the callback."""
    _require_enabled()
    user = await get_signed_in_user_or_none(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    async with db_manager.session() as session:
        if await _expert_of(session, user) is None:
            raise HTTPException(status_code=404, detail="Not Found")
    # Older Calendar buttons and bookmarks went straight to this URL.
    if sources is None:
        return RedirectResponse("/experts/calendar/google/connect", status_code=303)
    state = connections.generate_state()
    try:
        url, verifier = connections.build_authorization_url(["calendar"], _callback_uri(request), state)
    except ValueError as error:
        raise HTTPException(status_code=503, detail="Google Calendar is unavailable") from error
    response = RedirectResponse(url, status_code=303)
    response.set_cookie(
        STATE_COOKIE, state, max_age=COOKIE_MAX_AGE, path=CALLBACK_PATH, httponly=True, secure=True, samesite="lax",
    )
    response.set_cookie(
        VERIFIER_COOKIE, verifier, max_age=COOKIE_MAX_AGE, path=CALLBACK_PATH,
        httponly=True, secure=True, samesite="lax",
    )
    return response


@router.get("/auth/expert-calendar/callback", response_model=None)
async def callback(
    request: Request,
    code: str | None = Query(None, max_length=2048),
    state: str | None = Query(None, max_length=256),
    error: str | None = Query(None, max_length=200),
) -> RedirectResponse:
    """Back from Google: cancel goes to ?google=cancelled; a missing or
    mismatched state, no session, a non-expert or a bad code goes to
    ?google=error; success links the connection and goes to ?google=connected."""
    _require_enabled()
    if error:
        return _back("cancelled" if error == "access_denied" else "error")
    expected = request.cookies.get(STATE_COOKIE) or ""
    if not code or not state or not expected or not hmac.compare_digest(expected, state):
        return _back("error")
    user = await get_signed_in_user_or_none(request)
    if user is None:
        return _back("error")
    async with db_manager.session() as session:
        expert = await _expert_of(session, user)
        if expert is None:
            return _back("error")
        expert_id = expert.id
    verifier = request.cookies.get(VERIFIER_COOKIE)
    try:
        connection, _ = await asyncio.wait_for(
            connections.complete_connection(
                code, _callback_uri(request), ["calendar"], verifier,
                onboarding_user_id=user.id, merge_scopes=True, require_calendar=True,
            ),
            timeout=google.GOOGLE_TIMEOUT_SECONDS,
        )
    except connections.CalendarNotGranted:
        return _back("permission")
    except connections.DifferentGoogleAccount:
        return _back("account")
    except Exception as failure:  # noqa: BLE001 - every exchange failure is the same ?google=error
        logger.warning("expert google calendar callback failed", extra={"error": type(failure).__name__})
        return _back("error")
    if not google.CALENDAR_SCOPES.intersection(connection.granted_scopes):
        return _back("permission")
    async with db_manager.session() as session:
        expert = (await session.execute(
            select(Expert).where(Expert.id == expert_id).with_for_update()
        )).scalar_one_or_none()
        if expert is None:
            return _back("error")
        expert.calendar_google_connection_id = connection.id
        await session.flush()
    await google.forget_error(expert_id)
    await google.invalidate(expert_id)
    return _back("connected")
