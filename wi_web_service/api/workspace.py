"""/workspace mockup's endpoints - reply-channel preference and the
connectors list (today: just Google - see AVAILABLE_SOURCES in auth/oauth.py
for the only connector type that exists).
"""
import logging
from datetime import datetime, timezone
from typing import List

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import GoogleConnection, GoogleConnectionStatus, User
from wi_data_access.utils.database import db_manager

from ..auth.session import CurrentUser
from ..config import get_settings

router = APIRouter(prefix="/api", tags=["workspace"])
logger = logging.getLogger("wi_web_service")

REPLY_CHANNELS = ("messages", "whatsapp")


class ConnectorInfo(BaseModel):
    key: str
    name: str
    connected: bool
    google_email: str | None = None


class WorkspaceResponse(BaseModel):
    name: str | None
    avatar_url: str | None
    reply_channel: str
    phone_number: str | None
    wi_whatsapp_number: str
    connectors: List[ConnectorInfo]
    connected_count: int


@router.get("/workspace", response_model=WorkspaceResponse)
async def get_workspace(user: User = CurrentUser):
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == user.id,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
        )
        active_connection = result.scalars().first()

    connectors = [
        ConnectorInfo(
            key="google",
            name="Google Workspace",
            connected=active_connection is not None,
            google_email=active_connection.google_email if active_connection else None,
        )
    ]
    return WorkspaceResponse(
        name=user.name,
        avatar_url=user.avatar_url,
        reply_channel=user.reply_channel,
        phone_number=user.phone_number,
        wi_whatsapp_number=get_settings().twilio.whatsapp_number,
        connectors=connectors,
        connected_count=sum(1 for c in connectors if c.connected),
    )


class ContactChannelRequest(BaseModel):
    reply_channel: str


@router.patch("/workspace/contact-channel", response_model=WorkspaceResponse)
async def set_contact_channel(body: ContactChannelRequest, user: User = CurrentUser):
    if body.reply_channel not in REPLY_CHANNELS:
        raise HTTPException(
            status_code=400, detail=f"reply_channel must be one of {REPLY_CHANNELS}"
        )
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        db_user.reply_channel = body.reply_channel
        await session.flush()
    return await get_workspace(db_user)


@router.post("/connectors/google/disconnect", response_model=WorkspaceResponse)
async def disconnect_google(user: User = CurrentUser):
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == user.id,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
        )
        connection = result.scalars().first()
        if connection is None:
            raise HTTPException(status_code=404, detail="No active Google connection")
        connection.status = GoogleConnectionStatus.DISCONNECTED
        connection.disconnected_at = datetime.now(timezone.utc)

        db_user = await session.get(User, user.id)
        db_user.avatar_url = None
        db_user.name = None
        await session.flush()

    # Graph data is deliberately NOT deleted on disconnect (was: DELETE
    # /users/{id}/graph) - a disconnect is not "forget this user," it's
    # "stop pulling new data for now." Reconnecting later resumes against
    # the same, already-built knowledge graph instead of starting over.
    #
    # Any sync still mid-run for this user needs to actually stop, though -
    # a disconnect used to leave it running blind, still writing episodes
    # for a connection that's no longer supposed to be active (see
    # sync_jobs.cancel_requested / POST /sync/cancel, wi_ingestion/main.py).
    # Best-effort like the old graph-delete call was: never fail the
    # disconnect itself over an unreachable wi_ingestion.
    pipeline_url = get_data_access_settings().ingestion.pipeline_url
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            await client.post(f"{pipeline_url}/sync/cancel/{user.id}")
    except httpx.HTTPError:
        logger.error(
            "google disconnected but could not reach wi_ingestion to cancel any running sync for user=%s",
            user.id, exc_info=True,
        )

    return await get_workspace(db_user)
