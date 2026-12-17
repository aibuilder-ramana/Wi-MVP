"""Sign-in by WhatsApp code: request a code, verify it (a session), sign out."""
import logging

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from wi_common.db.session import db_manager
from wi_common.utils.phone import find_user_by_phone, normalize_phone_number
from wi_web_service.auth import invites, otp, phone_signin
from wi_web_service.auth.session import (
    clear_session_cookie,
    revoke_sessions,
)

logger = logging.getLogger("wi_web_service")
router = APIRouter()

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


@router.post("/auth/otp/request", response_model=None)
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


@router.post("/auth/otp/verify", response_model=None)
async def verify_otp_and_login(body: OTPVerifyBody, request: Request, response: Response) -> dict[str, str | None]:
    try:
        await otp.verify_otp(body.phone_number, body.code)
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Please enter a valid phone number.") from error
    except otp.OTPRateLimited as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except otp.OTPInvalid as error:
        raise HTTPException(status_code=401, detail=str(error)) from error

    _, name = await phone_signin.sign_in_by_phone(request, response, body.phone_number, how="otp",
                                                  invite_code=body.invite_code)
    return {"status": "signed_in", "name": name}


@router.post("/auth/logout", response_model=None)
async def logout(request: Request, response: Response) -> dict[str, str]:
    await revoke_sessions(request)
    clear_session_cookie(response)
    return {"status": "signed_out"}
