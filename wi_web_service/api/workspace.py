"""/workspace mockup's endpoints - reply-channel preference and the
connectors list (today: just Google - see AVAILABLE_SOURCES in auth/oauth.py
for the only connector type that exists).
"""
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from wi_data_access.models import GoogleConnection, GoogleConnectionStatus, User
from wi_data_access.utils.database import db_manager

from ..auth.session import CurrentUser

router = APIRouter(prefix="/api", tags=["workspace"])

REPLY_CHANNELS = ("messages", "whatsapp")


class ConnectorInfo(BaseModel):
    key: str
    name: str
    connected: bool
    google_email: str | None = None


class WorkspaceResponse(BaseModel):
    reply_channel: str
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
        reply_channel=user.reply_channel,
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
    return await get_workspace(user)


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
        await session.flush()
    return await get_workspace(user)
