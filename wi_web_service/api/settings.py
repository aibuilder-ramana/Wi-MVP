"""/settings mockup's endpoints - GET/PATCH the current user's profile,
plus account deletion. The sign-in phone number is not user-changeable
here - it's fixed once set at login.
"""
import logging
from typing import Any, Dict, Optional

import httpx
from fastapi import APIRouter, Response
from pydantic import BaseModel

from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import User
from wi_data_access.utils.database import db_manager

from ..auth.session import CurrentUser, clear_session_cookie

logger = logging.getLogger("wi_web_service")

router = APIRouter(prefix="/api/me", tags=["settings"])


class MeResponse(BaseModel):
    name: Optional[str]
    avatar_url: Optional[str]
    phone_number: Optional[str]
    icloud_email: Optional[str]
    reply_channel: str
    preferences: Dict[str, Any]

    @classmethod
    def from_user(cls, user: User) -> "MeResponse":
        return cls(
            name=user.name,
            avatar_url=user.avatar_url,
            phone_number=user.phone_number,
            icloud_email=user.icloud_email,
            reply_channel=user.reply_channel,
            preferences=user.preferences,
        )


@router.get("", response_model=MeResponse)
async def get_me(user: User = CurrentUser):
    return MeResponse.from_user(user)


class UpdateMeRequest(BaseModel):
    preferences: Optional[Dict[str, Any]] = None


@router.patch("", response_model=MeResponse)
async def update_me(body: UpdateMeRequest, user: User = CurrentUser):
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        if body.preferences is not None:
            # Merge, don't replace - a client saving one toggle shouldn't
            # silently wipe every other preference it didn't send.
            db_user.preferences = {**db_user.preferences, **body.preferences}
        await session.flush()
        result = MeResponse.from_user(db_user)
    return result


@router.delete("")
async def delete_account(response: Response, user: User = CurrentUser):
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        await session.delete(db_user)

    pipeline_url = get_data_access_settings().ingestion.pipeline_url
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            await client.delete(f"{pipeline_url}/users/{user.id}/graph")
    except httpx.HTTPError:
        logger.error(
            "account deleted but could not reach wi_ingestion to delete graph data for user=%s",
            user.id, exc_info=True,
        )

    clear_session_cookie(response)
    return {"status": "deleted"}
