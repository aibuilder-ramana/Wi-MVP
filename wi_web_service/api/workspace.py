"""/workspace mockup's endpoints - reply-channel preference and the
connectors list (today: just Google - see AVAILABLE_SOURCES in auth/oauth.py
for the only connector type that exists).
"""
import logging
import re
from datetime import datetime, timezone
from typing import List, Optional

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from wi_connectors.wi_linkedin import lookup_linkedin_profile

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import GoogleConnection, GoogleConnectionStatus, User, UserLinkedInProfile
from wi_common.db.session import db_manager

from ..auth.session import CurrentUser
from ..config import get_settings

router = APIRouter(prefix="/api", tags=["workspace"])
logger = logging.getLogger("wi_web_service")

REPLY_CHANNELS = ("messages", "whatsapp")

# Same pattern as wi_super_root/agent/tools/linkedin_tool.py's
# _LINKEDIN_URL_RE - duplicated rather than imported, since wi_web_service
# and wi_super_root deliberately share no code of their own, only the
# wi_linkedin lookup package and the users DB underneath both of them.
_LINKEDIN_URL_RE = re.compile(
    r"(?:https?://)?(?:[a-z]{2}\.)?(?:www\.)?(?:linkedin\.com/\S+|lnkd\.in/\S+)", re.IGNORECASE,
)


def _normalize_linkedin_url(raw: str) -> Optional[str]:
    match = _LINKEDIN_URL_RE.search(raw)
    if not match:
        return None
    matched = match.group(0)
    return matched if matched.lower().startswith("http") else f"https://{matched}"


class ConnectorInfo(BaseModel):
    key: str
    name: str
    connected: bool
    google_email: str | None = None
    linkedin_url: str | None = None
    is_demo: bool = False


class ConnectLinkedinRequest(BaseModel):
    linkedin_url: str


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


@router.get("/workspace", response_model=WorkspaceResponse)
async def get_workspace(request: Request, user: User = CurrentUser):
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == user.id,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
        )
        active_connection = result.scalars().first()
        linkedin_profile = await session.get(UserLinkedInProfile, user.id)

    # Read straight off the already-fetched connection's own column (the
    # authoritative source - see wi_common/utils/demo.py) rather
    # than re-deriving it from the domain - which account is flagged
    # is_demo and which domain a visitor connects from are two different
    # questions (e.g. a user who connected via demo.getwi.app a while
    # back, now browsing beta.getwi.app with the same session).
    is_demo = bool(active_connection and active_connection.is_demo)

    # Meta is the sole WhatsApp channel (2026-10, Twilio removed) - a real
    # WhatsApp Business number has no sandbox opt-in step, so no join
    # phrase to prefill. Empty means the WhatsApp channel toggle has
    # nothing to deep-link to yet.
    whatsapp_number = get_settings().meta_whatsapp.display_number
    whatsapp_join_code = None

    connectors = [
        ConnectorInfo(
            key="google",
            name="Google Workspace",
            connected=active_connection is not None,
            google_email=active_connection.google_email if active_connection else None,
            is_demo=is_demo,
        ),
        # Connectable from either side - pasting a profile link to
        # career_context's prompt in WhatsApp (wi_super_root/agent/tools/
        # linkedin_tool.py), or POST /api/connectors/linkedin/connect
        # below, right here on the website. Same underlying row either
        # way. SMS moved out of this real-connectors list (2026-11-06,
        # per explicit direction) - it was already purely cosmetic (see
        # connect_sms's docstring: no sync, no real messages, just a
        # stored on/off flag) and is now just a "Coming soon" row like
        # the rest, alongside Google Workspace and LinkedIn as the only
        # two real entries.
        ConnectorInfo(
            key="linkedin",
            name="LinkedIn",
            connected=linkedin_profile is not None,
            linkedin_url=linkedin_profile.linkedin_url if linkedin_profile else None,
        ),
    ]
    return WorkspaceResponse(
        name=user.name,
        avatar_url=user.avatar_url,
        reply_channel=user.reply_channel,
        phone_number=user.phone_number,
        wi_whatsapp_number=whatsapp_number,
        wi_whatsapp_join_code=whatsapp_join_code,
        wi_sms_number=None,
        connectors=connectors,
        connected_count=sum(1 for c in connectors if c.connected),
    )


class ContactChannelRequest(BaseModel):
    reply_channel: str


@router.patch("/workspace/contact-channel", response_model=WorkspaceResponse)
async def set_contact_channel(request: Request, body: ContactChannelRequest, user: User = CurrentUser):
    if body.reply_channel not in REPLY_CHANNELS:
        raise HTTPException(
            status_code=400, detail=f"reply_channel must be one of {REPLY_CHANNELS}"
        )
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        db_user.reply_channel = body.reply_channel
        await session.flush()
    return await get_workspace(request, db_user)


@router.post("/connectors/google/disconnect", response_model=WorkspaceResponse)
async def disconnect_google(request: Request, user: User = CurrentUser):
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
    # sync_jobs.cancel_requested / POST /sync/cancel, wi_connectors/main.py).
    # Best-effort like the old graph-delete call was: never fail the
    # disconnect itself over an unreachable wi_connectors.
    pipeline_url = get_data_access_settings().ingestion.pipeline_url
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            await client.post(f"{pipeline_url}/sync/cancel/{user.id}")
    except httpx.HTTPError:
        logger.error(
            "google disconnected but could not reach wi_connectors to cancel any running sync for user=%s",
            user.id, exc_info=True,
        )

    # Best-effort, same reasoning as the sync-cancel call above: tells
    # Google to actually stop pushing Gmail notifications for this
    # connection instead of leaving it to expire on its own over the
    # next 7 days. By connection_id, not user_id - this connection is
    # already DISCONNECTED by the time this runs, so a user_id-keyed
    # "active connection" lookup on wi_connectors's side would find
    # nothing (see push_gmail.stop_watch's own docstring).
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            await client.post(f"{pipeline_url}/push/gmail/stop/{connection.id}")
    except httpx.HTTPError:
        logger.error(
            "google disconnected but could not reach wi_connectors to stop its gmail watch for connection=%s",
            connection.id, exc_info=True,
        )

    return await get_workspace(request, db_user)


@router.post("/connectors/sms/connect", response_model=WorkspaceResponse)
async def connect_sms(request: Request, user: User = CurrentUser):
    """No real SMS integration exists (there's no carrier/aggregator
    account behind this, unlike Google's real OAuth or WhatsApp's real
    Meta Business number) - this just flips a stored preference so the
    connector shows as connected. app_ui.py's connectSms() is what
    supplies the "Importing messages..." appearance client-side before
    calling this; the delay is cosmetic, not real import work.
    """
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        db_user.preferences = {**(db_user.preferences or {}), "sms_connected": True}
        await session.flush()
    return await get_workspace(request, db_user)


@router.post("/connectors/sms/disconnect", response_model=WorkspaceResponse)
async def disconnect_sms(request: Request, user: User = CurrentUser):
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        db_user.preferences = {**(db_user.preferences or {}), "sms_connected": False}
        await session.flush()
    return await get_workspace(request, db_user)


@router.post("/connectors/linkedin/connect", response_model=WorkspaceResponse)
async def connect_linkedin(body: ConnectLinkedinRequest, request: Request, user: User = CurrentUser):
    """Pasting a LinkedIn link directly on the website - same lookup+
    persist work as WhatsApp's connect_linkedin tool (wi_super_root/
    agent/tools/linkedin_tool.py's call to store_linkedin_profile),
    duplicated here rather than imported for the same reason
    disconnect_linkedin's own docstring gives: wi_web_service and
    wi_super_root share no code of their own, only the wi_linkedin
    lookup package and the users DB underneath both of them. Writes the
    exact same user_linkedin_profiles row either path takes, so
    get_stored_linkedin_context sees it as connected regardless of which
    side it was connected from.
    """
    normalized = _normalize_linkedin_url(body.linkedin_url)
    if normalized is None:
        raise HTTPException(status_code=400, detail="That doesn't look like a LinkedIn profile link")
    profile = await lookup_linkedin_profile(normalized)
    if not profile.found:
        raise HTTPException(status_code=422, detail="Couldn't find anything for that link")
    async with db_manager.session() as session:
        existing = await session.get(UserLinkedInProfile, user.id)
        if existing is None:
            existing = UserLinkedInProfile(user_id=user.id)
            session.add(existing)
        existing.linkedin_url = profile.linkedin_url
        existing.source = profile.source
        existing.raw_snippet = profile.raw_snippet
        existing.profile_data = profile.model_dump(
            include={"name", "headline", "location", "work_experience", "education", "skills", "summary"}
        )
        db_user = await session.get(User, user.id)
        await session.flush()
    return await get_workspace(request, db_user)


@router.post("/connectors/linkedin/disconnect", response_model=WorkspaceResponse)
async def disconnect_linkedin(request: Request, user: User = CurrentUser):
    """Mirrors the shape of disconnect_google/disconnect_sms above (same
    generic app_ui.py disconnectConnector(key) call, just a different
    key) - there's no live connection to flip a status on here, so this
    just deletes the stored lookup outright. get_stored_linkedin_context
    (wi_super_root/agent/helpers/_linkedin.py) then correctly reports
    nothing on file again, so the next career question re-prompts for a
    LinkedIn link instead of reusing stale data.
    """
    async with db_manager.session() as session:
        profile = await session.get(UserLinkedInProfile, user.id)
        if profile is not None:
            await session.delete(profile)
        db_user = await session.get(User, user.id)
        await session.flush()
    return await get_workspace(request, db_user)
