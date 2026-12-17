"""Registering a WhatsApp number on a website account (Channels page).

Wi's account is the Google sign-in; WhatsApp is the channel for reminders,
nudges and chatting with Wi on the phone. Adding it:

    POST /api/me/whatsapp/code     {phone_number}         -> a code on WhatsApp (auth/otp.py)
    POST /api/me/whatsapp/verify   {phone_number, code}   -> the number is this account's

When that number already has a Wi account (someone who used Wi on WhatsApp
before signing in on the website), the two are one person: this account is
folded into the WhatsApp one (auth/merge.py), which keeps its history,
reminders and connections, and the browser is signed in to it.
"""
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_common.utils.phone import find_user_by_phone, normalize_phone_number
from wi_web_service.auth import otp
from wi_web_service.auth.merge import merge_accounts
from wi_web_service.auth.session import CurrentUser, issue_session_cookie

router = APIRouter(prefix="/api/me/whatsapp", tags=["whatsapp-number"])
logger = logging.getLogger("wi_web_service.api.whatsapp_number")

BAD_NUMBER = "Please enter a valid WhatsApp number, with the country code."


class CodeRequest(BaseModel):
    phone_number: str = Field(min_length=6, max_length=32)


class VerifyRequest(CodeRequest):
    code: str = Field(min_length=4, max_length=10)


@router.post("/code", response_model=dict)
async def send_code(body: CodeRequest, user: User = CurrentUser) -> dict[str, str]:
    if user.phone_number:
        raise HTTPException(status_code=409, detail="This account already has a WhatsApp number.")
    try:
        await otp.generate_and_send_otp(body.phone_number)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=BAD_NUMBER) from error
    except otp.OTPRateLimited as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except otp.OTPSendFailed as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    return {"status": "sent"}


@router.post("/verify", response_model=dict)
async def verify_code(body: VerifyRequest, response: Response, user: User = CurrentUser) -> dict[str, Any]:
    try:
        await otp.verify_otp(body.phone_number, body.code)
        phone = normalize_phone_number(body.phone_number)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=BAD_NUMBER) from error
    except otp.OTPRateLimited as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except otp.OTPInvalid as error:
        raise HTTPException(status_code=401, detail=str(error)) from error

    async with db_manager.session() as session:
        owner = await find_user_by_phone(session, phone)
        if owner is None:
            account = await session.get(User, user.id)
            if account is None:
                raise HTTPException(status_code=401, detail="Not signed in")
            account.phone_number = phone
            await session.commit()
            logger.info("whatsapp number registered", extra={"user_id": str(user.id)})
            return {"status": "registered", "merged": False}
        owner_id = owner.id
    if owner_id == user.id:
        return {"status": "registered", "merged": False}
    # The number is someone's Wi account already - the same person: keep that one.
    if not await merge_accounts(user.id, owner_id):
        raise HTTPException(status_code=503, detail="Couldn't link your WhatsApp account just now. Please try again.")
    issue_session_cookie(response, owner_id)
    logger.info("whatsapp number registered by merging", extra={"from_user_id": str(user.id),
                                                               "into_user_id": str(owner_id)})
    return {"status": "registered", "merged": True}
