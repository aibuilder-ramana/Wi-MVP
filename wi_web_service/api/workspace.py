"""/workspace mockup's endpoints - reply-channel preference and the
connectors list (today: just Google - see AVAILABLE_SOURCES in auth/oauth.py
for the only connector type that exists).
"""
import logging
from datetime import datetime, timezone
from typing import List

import uuid

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException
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
    # (the authoritative source - see wi_data_access/utils/demo.py)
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


async def _seed_demo_data_background(user_id: uuid.UUID) -> None:
    """Runs after connect_demo_google's response has already been sent
    (see its use of BackgroundTasks below) - seeding 6 sample items
    through Graphiti's real add_episode (LLM extraction + embedding per
    item) was measured taking 60-90+ seconds end to end, which is far
    past what a synchronous button click should ever block on. A request
    that slow is also at real risk of being killed by an intermediate
    proxy (Cloudflare/Railway edge) before wi_web_service's own 120s
    client timeout even fires - confirmed 2026-09 as the actual cause of
    a real "demo account setup got stuck" report: the clone itself
    succeeds immediately, only the sample-data seed was ever slow.
    """
    pipeline_url = get_data_access_settings().ingestion.pipeline_url
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{pipeline_url}/admin/seed-sample-data", json={"user_id": str(user_id)},
            )
        response.raise_for_status()
    except httpx.HTTPError as error:
        logger.error(
            "demo Google connection created but seeding this user's graph failed: %s",
            error, exc_info=True,
        )


@router.post("/connectors/google/connect-demo", response_model=WorkspaceResponse)
async def connect_demo_google(background_tasks: BackgroundTasks, user: User = CurrentUser):
    """Instead of a real Google OAuth grant, clones the designated demo
    account's GoogleConnection onto this user - same google_subject_id/
    encrypted_refresh_token, new id/user_id (satisfies the model's
    (user_id, google_subject_id) unique constraint, since user_id
    differs) - and seeds this user's OWN graph with the same synthetic
    sample data /admin/seed-sample-data always writes, in the background
    (see _seed_demo_data_background) so this endpoint itself returns as
    soon as the connection is cloned, not after that seeding finishes.
    Each demo user gets a private copy, not a shared graph - option A
    from the "can multiple users share one Google account" discussion -
    so this looks and behaves exactly like a real, isolated account from
    here on. No real sync is triggered; that's the entire point of this
    path. The workspace this response returns already reflects the new
    connector as connected; the seeded sample data simply isn't queryable
    yet for the handful of seconds until the background task finishes -
    an acceptable, much better trade than blocking the click on it.
    """
    if not get_data_access_settings().feature_flags.google_connectors_enabled:
        raise HTTPException(status_code=400, detail="Connecting a Google account is temporarily disabled.")
    demo_email = get_settings().app.demo_google_email
    if not demo_email:
        raise HTTPException(status_code=400, detail="No demo account is configured")

    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.google_email == demo_email,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            ).order_by(GoogleConnection.connected_at.desc())
        )
        source = result.scalars().first()
        if source is None:
            raise HTTPException(status_code=404, detail="The demo account isn't connected right now")

        result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == user.id,
                GoogleConnection.google_subject_id == source.google_subject_id,
            )
        )
        clone = result.scalars().first()
        already_cloned = clone is not None
        if clone is None:
            clone = GoogleConnection(
                user_id=user.id,
                provider=source.provider,
                google_subject_id=source.google_subject_id,
                google_email=source.google_email,
                display_name=source.display_name,
                encrypted_refresh_token=source.encrypted_refresh_token,
                granted_scopes=source.granted_scopes,
                status=GoogleConnectionStatus.ACTIVE,
                is_demo=True,
            )
            session.add(clone)
        else:
            clone.status = GoogleConnectionStatus.ACTIVE
            clone.disconnected_at = None
            clone.is_demo = True

        # Cosmetic only - avatar/name copied from the demo account's real
        # owner, cached from that account's own original OAuth connect,
        # rather than a fresh People API call for every new demo user.
        source_owner = await session.get(User, source.user_id)
        db_user = await session.get(User, user.id)
        if source_owner is not None and source_owner.avatar_url:
            db_user.avatar_url = source_owner.avatar_url
        if source.display_name:
            db_user.name = source.display_name
        await session.flush()

    if not already_cloned:
        # Only on first-ever clone for this user - re-picking demo after a
        # disconnect shouldn't duplicate episodes in their already-seeded
        # graph. Backgrounded (see _seed_demo_data_background) so this
        # request returns immediately instead of blocking on it.
        background_tasks.add_task(_seed_demo_data_background, user.id)

    return await get_workspace(db_user)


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
