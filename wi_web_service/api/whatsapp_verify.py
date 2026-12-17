"""Verify a WhatsApp number by sending Wi a message (expert sign-up, owner
2026-12-16; wi_common/whatsapp_verify.py has the flow).

    POST /api/whatsapp-verify/start       {phone_number}: the ref and the WhatsApp link
                                          with the message typed; the browser's secret cookie
    GET  /api/whatsapp-verify/status      pending | verified (this browser is now signed in) |
                                          mismatch (the message came from another number) | none
    POST /api/whatsapp-verify/use-sender  mismatch: sign in with the number it came from
    POST /api/whatsapp-verify/resume      {token}: the link Wi sent back on WhatsApp, opened
                                          on the phone - signs that browser in

Someone already signed in with a number never needs this (the page skips
the step). Polling /status is the waiting screen's own, only while it waits.
"""
import logging
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from wi_common import whatsapp_verify as verify
from wi_common.db.session import db_manager
from wi_common.utils.phone import phone_digits
from wi_web_service.auth import phone_signin, rate_limit
from wi_web_service.config import get_settings

logger = logging.getLogger("wi_web_service.api.whatsapp_verify")

router = APIRouter(prefix="/api/whatsapp-verify", tags=["whatsapp-verify"])

COOKIE = "wi_wa_verify"
STARTS_PER_HOUR_PER_IP = 10
STARTS_PER_HOUR_PER_NUMBER = 5
HOUR = 3600


class StartBody(BaseModel):
    phone_number: str = Field(max_length=32)


class ResumeBody(BaseModel):
    token: str = Field(max_length=64)


def _ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")


def _whatsapp_link(text: str) -> str:
    number = phone_digits(get_settings().meta_whatsapp.display_number or "")
    return f"https://wa.me/{number}?text={quote(text)}"


def _set_cookie(response: Response, secret: str) -> None:
    response.set_cookie(COOKIE, secret, max_age=verify.VERIFY_MINUTES * 60, httponly=True, secure=True,
                        samesite="lax", path="/api/whatsapp-verify")


def _clear_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/api/whatsapp-verify", secure=True, httponly=True, samesite="lax")


@router.post("/start")
async def start(body: StartBody, request: Request, response: Response) -> dict[str, object]:
    digits = phone_digits(body.phone_number)
    if not await rate_limit.check_and_increment(f"wa-verify-ip:{_ip(request)}", STARTS_PER_HOUR_PER_IP, HOUR) \
            or not await rate_limit.check_and_increment(f"wa-verify-number:{digits}", STARTS_PER_HOUR_PER_NUMBER, HOUR):
        raise HTTPException(status_code=429, detail="Too many tries. Please wait a while and try again.")
    secret = verify.new_secret()
    try:
        async with db_manager.session() as session:
            row = await verify.start(session, body.phone_number, secret, replaces=request.cookies.get(COOKIE))
            ref = row.ref
            await session.commit()
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Please enter a valid mobile number.") from error
    _set_cookie(response, secret)
    text = verify.prefilled_text(ref)
    return {"ref": ref, "text": text, "whatsapp_url": _whatsapp_link(text), "expires_minutes": verify.VERIFY_MINUTES}


@router.get("/status")
async def status(request: Request, response: Response) -> dict[str, object]:
    async with db_manager.session() as session:
        row = await verify.for_browser(session, request.cookies.get(COOKIE))
        if row is None:
            return {"status": "none"}
        if row.status == "pending":
            return {"status": "pending", "ref": row.ref}
        if row.status == "mismatch":
            return {"status": "mismatch", "entered": verify.masked(row.phone_number),
                    "sent_from": verify.masked(row.from_number)}
        phone = row.phone_number
        verify.spend_browser(row)
        await session.commit()
    await phone_signin.sign_in_by_phone(request, response, phone, how="whatsapp_message")
    _clear_cookie(response)
    return {"status": "verified", "phone": verify.masked(phone)}


@router.post("/use-sender")
async def use_sender(request: Request, response: Response) -> dict[str, object]:
    """The message came from another number than the one typed: that number
    is the one WhatsApp proved, so it's the one signed in with."""
    async with db_manager.session() as session:
        row = await verify.for_browser(session, request.cookies.get(COOKIE))
        if row is None or row.status != "mismatch" or not row.from_number:
            raise HTTPException(status_code=409, detail="Nothing to confirm - start again.")
        sender = row.from_number
        verify.spend_browser(row)
        await session.commit()
    await phone_signin.sign_in_by_phone(request, response, sender, how="whatsapp_message")
    _clear_cookie(response)
    return {"status": "verified", "phone": verify.masked(sender)}


@router.post("/resume")
async def resume(body: ResumeBody, request: Request, response: Response) -> dict[str, object]:
    async with db_manager.session() as session:
        row = await verify.for_resume(session, body.token)
        if row is None:
            raise HTTPException(status_code=410, detail="This link has expired. Start again on the website.")
        phone = row.phone_number
        verify.spend_resume(row)
        await session.commit()
    await phone_signin.sign_in_by_phone(request, response, phone, how="whatsapp_message")
    return {"status": "verified", "phone": verify.masked(phone)}
