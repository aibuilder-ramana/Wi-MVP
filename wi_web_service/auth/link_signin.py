"""Sign-in by a link sent on WhatsApp (owner, 2026-12-31: "the user enters
their number and gets a link in WhatsApp; tapping it signs them in"). It
replaces the 6-digit code once SIGNIN_LINK_ENABLED is on; until then the code
(routes.py) is the way in and these routes answer 404.

1. POST /auth/link/request {phone_number, invite_code?}: the same sign-up
   rules as the code (invites.py), per-number send limits, then the approved
   template SIGNIN_LINK_TEMPLATE with a button to https://<site>/l/<token>.
   The browser that asked gets a short-lived httpOnly "waiting" cookie.
2. GET /l/<token>: never signs in by itself (link scanners and previews
   fetch links): it sends the browser to /signin/link#<token>, a page that
   POSTs the token from the #fragment, which never reaches a server log.
3. POST /auth/link/open {token}: the token is good once, for LINK_TTL. The
   browser that opened it is signed in (phone_signin.py: a new number gets
   its account, a visitor's free chat is kept).
4. POST /auth/link/status: the browser still waiting (the laptop where the
   number was typed, when the link was opened on the phone) asks every few
   seconds; once the link was opened it is signed in too (owner: both).

Tokens are Fernet (ENCRYPTION_KEY): the number inside is never readable from
the link. Single use by auth_store.use_token; the "opened" mark for the
waiting browser is a code in auth_store under "link:<number>". Nothing here
logs a token or a number (the logger masks numbers; /l/<token> is masked in
access logs and traces, llm_gateway.pii).
"""
import asyncio
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from wi_common.security.encryption import TokenEncryption
from wi_common.utils.phone import normalize_phone_number
from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig, Sent
from wi_web_service.auth import phone_signin, store
from wi_web_service.auth.cookie_domain import cookie_domain
from wi_web_service.auth.rate_limit import check_and_increment
from wi_web_service.auth.routes import _check_signup_allowed
from wi_web_service.config import get_settings

logger = logging.getLogger("wi_web_service.auth.link_signin")
router = APIRouter()

LINK_TTL = timedelta(minutes=10)
MAX_SENDS_PER_HOUR = 5
WAIT_COOKIE = "wi_signin_wait"
PAGE = "/signin/link"
LINK = "link"
WAIT = "wait"

_whatsapp_client = MetaWhatsAppClient(MetaWhatsAppConfig())


def enabled() -> bool:
    return get_settings().app.signin_link_enabled


def _on() -> None:
    if not enabled():
        raise HTTPException(status_code=404, detail="Not found")


def _now() -> datetime:
    return datetime.now(UTC)


def _seal(payload: dict[str, Any]) -> str:
    # Fernet tokens are URL-safe base64; the "=" padding is dropped for the link and put back on reading.
    return TokenEncryption().encrypt(payload).rstrip("=")


def _open(token: str, kind: str) -> dict[str, Any] | None:
    """The token's contents when it is ours, of this kind and not expired."""
    try:
        payload = TokenEncryption().decrypt(token + "=" * (-len(token) % 4))
    except (InvalidToken, ValueError, UnicodeError):
        return None
    if payload.get("k") != kind or not isinstance(payload.get("x"), (int, float)) or payload["x"] <= _now().timestamp():
        return None
    return payload


def _opened_key(phone: str) -> str:
    return f"link:{phone}"


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"


def _set_wait_cookie(response: Response, value: str) -> None:
    response.set_cookie(WAIT_COOKIE, value, max_age=int(LINK_TTL.total_seconds()), httponly=True, secure=True,
                        samesite="lax", domain=cookie_domain())


def _clear_wait_cookie(response: Response) -> None:
    response.delete_cookie(WAIT_COOKIE, domain=cookie_domain(), secure=True, httponly=True, samesite="lax")


@router.get("/auth/methods", response_model=None)
async def methods() -> dict[str, bool]:
    """Which sign-in the page shows: the link, or the 6-digit code."""
    return {"link": enabled()}


class LinkRequestBody(BaseModel):
    phone_number: str
    invite_code: str | None = None


@router.post("/auth/link/request", response_model=None)
async def request_link(body: LinkRequestBody, response: Response) -> dict[str, str]:
    _on()
    try:
        phone = normalize_phone_number(body.phone_number)
        await _check_signup_allowed(phone, body.invite_code)
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Please enter a valid phone number.") from error
    if not await check_and_increment(f"link_send:{phone}", MAX_SENDS_PER_HOUR, 3600):
        raise HTTPException(status_code=429, detail="Too many links asked for this number. Please wait a while and try again.")

    expires = (_now() + LINK_TTL).timestamp()
    nonce = secrets.token_urlsafe(16)
    common = {"p": phone, "n": nonce, "i": body.invite_code, "x": expires}
    link_token = _seal({**common, "k": LINK})
    settings = get_settings().app
    result = await asyncio.to_thread(
        _whatsapp_client.send_url_button_template, phone.lstrip("+"), settings.signin_link_template,
        settings.signin_link_language, link_token,
    )
    if not isinstance(result, Sent):
        logger.error("sign-in link send failed for %s: %r", phone, result)
        raise HTTPException(status_code=502, detail="Could not send the link over WhatsApp - please try again in a moment.")
    _set_wait_cookie(response, _seal({**common, "k": WAIT}))
    _no_store(response)
    return {"status": "sent"}


@router.get("/l/{token}", include_in_schema=False)
async def follow_link(token: str) -> RedirectResponse:
    """Never signs in on a GET: the page signs in with a POST (see the module docstring)."""
    _on()
    response = RedirectResponse(f"{PAGE}#{token}", status_code=303)
    _no_store(response)
    return response


class LinkOpenBody(BaseModel):
    token: str


@router.post("/auth/link/open", response_model=None)
async def open_link(body: LinkOpenBody, request: Request, response: Response) -> dict[str, str | None]:
    _on()
    _no_store(response)
    payload = _open(body.token.strip(), LINK)
    if payload is None or not await store.current().use_token(body.token.strip(), datetime.fromtimestamp(payload["x"], UTC)):
        logger.warning("sign-in link refused (unknown, expired or used)")
        raise HTTPException(status_code=410, detail="This link has expired or was already used. Ask for a new one.")
    phone, expires = str(payload["p"]), datetime.fromtimestamp(payload["x"], UTC)
    _, name = await phone_signin.sign_in_by_phone(request, response, phone, how="whatsapp_link",
                                                  invite_code=payload.get("i"))
    # The browser where the number was typed, if another one, may now come in too (status below).
    # The waiting cookie stays: in the same browser, the tab that asked comes in through status too.
    await store.current().save_code(_opened_key(phone), str(payload["n"]), expires)
    return {"status": "signed_in", "name": name}


@router.post("/auth/link/status", response_model=None)
async def link_status(request: Request, response: Response) -> dict[str, str | None]:
    """"waiting" until the link is opened, then "signed_in" (this browser too); "expired" after LINK_TTL."""
    _on()
    _no_store(response)
    payload = _open(request.cookies.get(WAIT_COOKIE, ""), WAIT)
    if payload is None:
        _clear_wait_cookie(response)
        return {"status": "expired"}
    phone = str(payload["p"])
    if await store.current().check_code(_opened_key(phone), str(payload["n"]), _now()) != "ok":
        return {"status": "waiting"}
    _, name = await phone_signin.sign_in_by_phone(request, response, phone, how="whatsapp_link",
                                                  invite_code=payload.get("i"))
    _clear_wait_cookie(response)
    return {"status": "signed_in", "name": name}
