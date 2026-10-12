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
    is_demo: bool = False


class WorkspaceResponse(BaseModel):
    name: str | None
    avatar_url: str | None
    reply_channel: str
    phone_number: str | None
    wi_whatsapp_number: str
    wi_whatsapp_join_code: str | None = None
    wi_sms_number: str | None = None
    connectors: List[ConnectorInfo]
    connected_count: int
    demo_account_available: bool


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

    demo_email = get_settings().app.demo_google_email
    # Read straight off the already-fetched connection's own column
    # (the authoritative source - see demo/wi_data_access_demo/utils/demo.py)
    # instead of re-deriving it via an email-string-compare against
    # demo_email, which could silently disagree with the real column if
    # that config value and GoogleConnection.is_demo ever drifted out of
    # sync with each other. demo_email itself is still needed below for
    # demo_account_available, a different question ("is a demo account
    # configured for signup at all") than "is THIS user's connection the
    # demo one."
    is_demo = bool(active_connection and active_connection.is_demo)

    # Prefer the real Meta WhatsApp Business number over the Twilio sandbox
    # number once one's configured (see config.MetaWhatsAppConfig) - Twilio
    # itself stays fully wired (OTP delivery, the sms: deep link below)
    # rather than being removed, this just changes which number the
    # WhatsApp channel toggle deep-links to. A real number has no sandbox
    # opt-in step, so no join phrase to prefill either.
    meta_whatsapp_number = get_settings().meta_whatsapp.display_number
    whatsapp_number = meta_whatsapp_number or get_settings().twilio.whatsapp_number
    whatsapp_join_code = None if meta_whatsapp_number else (get_settings().twilio.sandbox_join_code or None)

    connectors = [
        ConnectorInfo(
            key="google",
            name="Google Workspace",
            connected=active_connection is not None,
            google_email=active_connection.google_email if active_connection else None,
            is_demo=is_demo,
        ),
        ConnectorInfo(
            key="sms",
            name="SMS",
            # Purely cosmetic - see connect_sms's docstring. No sync, no
            # real messages, just a stored on/off flag.
            connected=bool((user.preferences or {}).get("sms_connected")),
        ),
    ]
    return WorkspaceResponse(
        name=user.name,
        avatar_url=user.avatar_url,
        reply_channel=user.reply_channel,
        phone_number=user.phone_number,
        wi_whatsapp_number=whatsapp_number,
        wi_whatsapp_join_code=whatsapp_join_code,
        wi_sms_number=get_settings().twilio.sms_number or None,
        connectors=connectors,
        connected_count=sum(1 for c in connectors if c.connected),
        demo_account_available=bool(demo_email),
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


@router.post("/connectors/sms/connect", response_model=WorkspaceResponse)
async def connect_sms(user: User = CurrentUser):
    """No real SMS integration exists (there's no carrier/aggregator
    account behind this, unlike Google's real OAuth or WhatsApp's real
    Twilio number) - this just flips a stored preference so the
    connector shows as connected. app_ui.py's connectSms() is what
    supplies the "Importing messages..." appearance client-side before
    calling this; the delay is cosmetic, not real import work.
    """
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        db_user.preferences = {**(db_user.preferences or {}), "sms_connected": True}
        await session.flush()
    return await get_workspace(db_user)


@router.post("/connectors/sms/disconnect", response_model=WorkspaceResponse)
async def disconnect_sms(user: User = CurrentUser):
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        db_user.preferences = {**(db_user.preferences or {}), "sms_connected": False}
        await session.flush()
    return await get_workspace(db_user)
