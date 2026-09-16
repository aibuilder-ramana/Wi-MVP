"""/settings mockup's endpoints - GET/PATCH the current user's profile, plus
proving ownership of a new sign-in phone before changing it, per the
production-grade checklist in ARCHITECTURE.md's wi_web_service section.
"""
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, EmailStr, Field

from wi_data_access.models import User
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.phone import normalize_phone_number

from ..auth import otp
from ..auth.session import CurrentUser

router = APIRouter(prefix="/api/me", tags=["settings"])


class MeResponse(BaseModel):
    name: Optional[str]
    phone_number: Optional[str]
    icloud_email: Optional[str]
    whatsapp_number: Optional[str]
    reply_channel: str
    preferences: Dict[str, Any]

    @classmethod
    def from_user(cls, user: User) -> "MeResponse":
        return cls(
            name=user.name,
            phone_number=user.phone_number,
            icloud_email=user.icloud_email,
            whatsapp_number=user.whatsapp_number,
            reply_channel=user.reply_channel,
            preferences=user.preferences,
        )


@router.get("", response_model=MeResponse)
async def get_me(user: User = CurrentUser):
    return MeResponse.from_user(user)


class UpdateMeRequest(BaseModel):
    name: Optional[str] = Field(default=None, max_length=255)
    preferences: Optional[Dict[str, Any]] = None


@router.patch("", response_model=MeResponse)
async def update_me(body: UpdateMeRequest, user: User = CurrentUser):
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        if body.name is not None:
            db_user.name = body.name
        if body.preferences is not None:
            # Merge, don't replace - a client saving one toggle shouldn't
            # silently wipe every other preference it didn't send.
            db_user.preferences = {**db_user.preferences, **body.preferences}
        await session.flush()
        result = MeResponse.from_user(db_user)
    return result


class IcloudEmailRequest(BaseModel):
    email: EmailStr


@router.post("/icloud-email", response_model=MeResponse)
async def link_icloud_email(body: IcloudEmailRequest, user: User = CurrentUser):
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        db_user.icloud_email = str(body.email)
        await session.flush()
        result = MeResponse.from_user(db_user)
    return result


class WhatsappNumberRequest(BaseModel):
    whatsapp_number: str


@router.patch("/whatsapp-number", response_model=MeResponse)
async def set_whatsapp_number(body: WhatsappNumberRequest, user: User = CurrentUser):
    try:
        normalized = normalize_phone_number(body.whatsapp_number)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        db_user.whatsapp_number = normalized
        await session.flush()
        result = MeResponse.from_user(db_user)
    return result


class PhoneChangeRequestBody(BaseModel):
    new_phone_number: str


@router.post("/phone/change/request")
async def request_phone_change(body: PhoneChangeRequestBody, user: User = CurrentUser):
    """Sends an OTP to the NEW number - phone_number only changes once that
    code is verified below, so this alone never mutates the account.
    """
    try:
        await otp.generate_and_send_otp(body.new_phone_number)
    except otp.OTPRateLimited as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"status": "sent"}


class PhoneChangeVerifyBody(BaseModel):
    new_phone_number: str
    code: str


@router.post("/phone/change/verify", response_model=MeResponse)
async def verify_phone_change(body: PhoneChangeVerifyBody, user: User = CurrentUser):
    try:
        await otp.verify_otp(body.new_phone_number, body.code)
    except otp.OTPInvalid as error:
        raise HTTPException(status_code=401, detail=str(error)) from error

    normalized = normalize_phone_number(body.new_phone_number)
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        db_user.phone_number = normalized
        await session.flush()
        result = MeResponse.from_user(db_user)
    return result
