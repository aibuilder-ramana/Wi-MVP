"""/settings mockup's endpoints - GET/PATCH the current user's profile,
plus account deletion. The sign-in phone number is not user-changeable
here - it's fixed once set at login.

Deleting the account needs a fresh WhatsApp code, not just the session
(CASA 2.4.1): POST /api/me/delete-code sends one to the account's own
number, and DELETE /api/me takes it.
"""
import logging
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_common.security.gate import ExpertSummary
from wi_common.utils.timezones import e164, phone_timezone
from wi_web_service.api import account_deletion
from wi_web_service.auth import otp
from wi_web_service.auth.session import CurrentUser, clear_session_cookie, signed_in_row
from wi_web_service.experts.gate.summary import expert_summary

logger = logging.getLogger("wi_web_service")

router = APIRouter(prefix="/api/me", tags=["settings"])


class MeResponse(BaseModel):
    name: str | None
    avatar_url: str | None
    phone_number: str | None
    icloud_email: str | None
    reply_channel: str
    preferences: dict[str, Any]
    timezone: str | None = None
    # The expert side, if any, from wi-expert (expert_gate/summary.py): null with
    # no expert, while EXPERT_ONBOARDING_ENABLED is off there, or if wi-expert is down.
    expert: ExpertSummary | None = None

    @classmethod
    def from_user(cls, user: User) -> "MeResponse":
        return cls(
            name=user.name,
            avatar_url=user.avatar_url,
            phone_number=user.phone_number,
            icloud_email=user.icloud_email,
            reply_channel=user.reply_channel,
            preferences=user.preferences,
            timezone=user.timezone,
        )


@router.get("", response_model=MeResponse)
async def get_me(user: User = CurrentUser) -> MeResponse:
    if not user.timezone:
        # Nothing stored yet (an older account): take the phone's country
        # code now and save it, so the page and Wi agree from here on.
        async with db_manager.session() as session:
            db_user = await signed_in_row(session, user)
            db_user.set_timezone(phone_timezone(e164(db_user.phone_number)), "phone")
            await session.flush()
            me = MeResponse.from_user(db_user)
    else:
        me = MeResponse.from_user(user)
    me.expert = await expert_summary(user.id)
    return me


class UpdateMeRequest(BaseModel):
    preferences: dict[str, Any] | None = None
    # The one time zone (users.timezone); setting it here is the user's
    # own choice, so it wins over the calendar's and the phone's.
    timezone: str | None = None


def check_timezone(zone: str | None) -> None:
    """A time zone must be a real IANA name - the WhatsApp agent and
    reminders read it to understand "4pm"."""
    if zone is None:
        return
    try:
        ZoneInfo(str(zone))
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(status_code=400, detail="Unknown time zone") from None


@router.patch("", response_model=MeResponse)
async def update_me(body: UpdateMeRequest, user: User = CurrentUser) -> MeResponse:
    check_timezone(body.timezone)
    async with db_manager.session() as session:
        db_user = await signed_in_row(session, user)
        if body.timezone is not None:
            db_user.set_timezone(body.timezone, "user")
        if body.preferences is not None:
            # Merge, don't replace - a client saving one toggle shouldn't
            # silently wipe every other preference it didn't send.
            db_user.preferences = {**db_user.preferences, **body.preferences}
        await session.flush()
        result = MeResponse.from_user(db_user)
    result.expert = await expert_summary(user.id)
    return result


class DeleteAccountRequest(BaseModel):
    code: str


@router.post("/delete-code", response_model=None)
async def send_delete_code(user: User = CurrentUser) -> dict[str, str]:
    """Sends a one-time code to the account's own WhatsApp number, to
    confirm a deletion. Same limits as a sign-in code."""
    if not user.phone_number:
        raise HTTPException(status_code=400, detail="This account has no phone number to confirm with.")
    try:
        await otp.generate_and_send_otp(user.phone_number)
    except otp.OTPRateLimited as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except otp.OTPSendFailed as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    return {"status": "sent"}


@router.delete("", response_model=None)
async def delete_account(
    body: DeleteAccountRequest, response: Response, user: User = CurrentUser,
) -> dict[str, str]:
    """Deletes everything: revokes Google access and stops the Gmail watch,
    then the conversation history, the graph and every database row (see
    account_deletion.py). Needs the code from /delete-code (401 if wrong or
    expired). A failure returns 503 so the user can retry."""
    if not user.phone_number:
        raise HTTPException(status_code=400, detail="This account has no phone number to confirm with.")
    try:
        await otp.verify_otp(user.phone_number, body.code)
    except otp.OTPRateLimited as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except otp.OTPInvalid as error:
        raise HTTPException(status_code=401, detail="Incorrect or expired code") from error
    try:
        await account_deletion.delete_account(user.id)
    except account_deletion.AccountDeletionFailed as error:
        logger.error("account deletion failed for user=%s", user.id, exc_info=True)
        raise HTTPException(status_code=503, detail="Could not delete your account right now. Please try again.") from error

    clear_session_cookie(response)
    return {"status": "deleted"}
