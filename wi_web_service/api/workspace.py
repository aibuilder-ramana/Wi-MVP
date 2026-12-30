"""/workspace mockup's endpoints - reply-channel preference and the
connectors list (today: just Google - see AVAILABLE_SOURCES in auth/oauth.py
for the only connector type that exists).
"""
import logging
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import ConnectorSyncState, GoogleConnection, GoogleConnectionStatus, User
from wi_common.db.session import db_manager
from wi_common.google.permissions import CALENDAR_READ, GMAIL_READ, capabilities
from wi_common.utils.linkedin import normalize_linkedin_url as _normalize_linkedin_url
from wi_connectors.wi_linkedin import LinkedInLookupUnavailable, lookup_linkedin_profile
from wi_web_service.api.account_deletion import end_google_connection
from wi_web_service.auth.session import CurrentUser, signed_in_row
from wi_web_service.config import get_settings

router = APIRouter(prefix="/api", tags=["workspace"])
logger = logging.getLogger("wi_web_service")

REPLY_CHANNELS = ("messages", "whatsapp")

class ConnectorInfo(BaseModel):
    key: str
    name: str
    connected: bool
    google_email: str | None = None
    google_permissions: list[str] | None = None
    delayed_google_sync: list[str] | None = None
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
    connectors: list[ConnectorInfo]
    connected_count: int


async def _delayed_sync(session: AsyncSession, connection: GoogleConnection | None) -> list[str] | None:
    """Allow setup time and flag only services for which this user granted read access."""
    now = datetime.now(UTC)
    if (not connection or connection.status != GoogleConnectionStatus.ACTIVE
            or connection.is_demo or connection.connected_at > now - timedelta(minutes=5)):
        return None
    enabled = {name: label for name, label, scopes in (
        ("gmail", "Gmail", GMAIL_READ), ("calendar", "Calendar", CALENDAR_READ),
    ) if scopes.intersection(connection.granted_scopes)}
    if not enabled:
        return None
    state = ConnectorSyncState
    ready = await session.scalars(select(state.connector_type).where(
        state.connection_id == connection.id, state.resource_key == "",
        state.channel_expiration_at > now, state.sync_token.is_not(None), state.sync_token != "",
        state.sync_status != "FAILED", (state.connector_type != "calendar") | state.channel_id.is_not(None),
    ))
    healthy = set(ready)
    return [label for name, label in enabled.items() if name not in healthy] or None


@router.get("/workspace", response_model=WorkspaceResponse)
async def get_workspace(request: Request, user: User = CurrentUser) -> WorkspaceResponse:
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == user.id,
                GoogleConnection.status != GoogleConnectionStatus.DISCONNECTED,
            )
        )
        active_connection = result.scalar_one_or_none()
        delayed = await _delayed_sync(session, active_connection)
        db_user = await session.get(User, user.id)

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
            connected=bool(active_connection and active_connection.status == GoogleConnectionStatus.ACTIVE),
            google_permissions=capabilities(active_connection.granted_scopes) if active_connection else None,
            google_email=active_connection.google_email if active_connection else None,
            delayed_google_sync=delayed,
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
            connected=bool(db_user and db_user.has_linkedin),
            linkedin_url=db_user.linkedin_url if db_user else None,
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
async def set_contact_channel(request: Request, body: ContactChannelRequest, user: User = CurrentUser) -> WorkspaceResponse:
    if body.reply_channel not in REPLY_CHANNELS:
        raise HTTPException(
            status_code=400, detail=f"reply_channel must be one of {REPLY_CHANNELS}"
        )
    async with db_manager.session() as session:
        db_user = await signed_in_row(session, user)
        db_user.reply_channel = body.reply_channel
        await session.flush()
    return await get_workspace(request, db_user)


@router.post("/connectors/google/disconnect", response_model=WorkspaceResponse)
async def disconnect_google(request: Request, user: User = CurrentUser) -> WorkspaceResponse:
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == user.id,
                GoogleConnection.status != GoogleConnectionStatus.DISCONNECTED,
            ).with_for_update()
        )
        connection = result.scalar_one_or_none()
        if connection is None:
            raise HTTPException(status_code=404, detail="No Google account to disconnect")
        # Keep the slot reserved during remote cleanup. A stalled disconnect can be retried.
        connection.status = GoogleConnectionStatus.ERROR
        connection.disconnected_at = datetime.now(UTC)
        db_user = await signed_in_row(session, user)

    # Graph data is deliberately NOT deleted on disconnect - a disconnect is
    # "stop pulling new data", not "forget me" (that is DELETE /api/me).
    # Stops any running sync and the Gmail watch, then revokes the grant at
    # Google and forgets the refresh token (account_deletion.py).
    await end_google_connection(connection.id, user.id)

    return await get_workspace(request, db_user)


@router.post("/connectors/sms/connect", response_model=WorkspaceResponse)
async def connect_sms(request: Request, user: User = CurrentUser) -> WorkspaceResponse:
    """No real SMS integration exists (there's no carrier/aggregator
    account behind this, unlike Google's real OAuth or WhatsApp's real
    Meta Business number) - this just flips a stored preference so the
    connector shows as connected. app_ui.py's connectSms() is what
    supplies the "Importing messages..." appearance client-side before
    calling this; the delay is cosmetic, not real import work.
    """
    async with db_manager.session() as session:
        db_user = await signed_in_row(session, user)
        db_user.preferences = {**(db_user.preferences or {}), "sms_connected": True}
        await session.flush()
    return await get_workspace(request, db_user)


@router.post("/connectors/sms/disconnect", response_model=WorkspaceResponse)
async def disconnect_sms(request: Request, user: User = CurrentUser) -> WorkspaceResponse:
    async with db_manager.session() as session:
        db_user = await signed_in_row(session, user)
        db_user.preferences = {**(db_user.preferences or {}), "sms_connected": False}
        await session.flush()
    return await get_workspace(request, db_user)


@router.post("/connectors/linkedin/connect", response_model=WorkspaceResponse)
async def connect_linkedin(body: ConnectLinkedinRequest, request: Request, user: User = CurrentUser) -> WorkspaceResponse:
    """Pasting a LinkedIn link directly on the website - same lookup+
    persist work as WhatsApp's connect_linkedin tool (wi_super_root/
    agent/connections/linkedin_tool.py's call to store_linkedin_profile),
    duplicated here rather than imported for the same reason
    disconnect_linkedin's own docstring gives: wi_web_service and
    wi_super_root share no code of their own, only the wi_linkedin
    lookup package and the users DB underneath both of them. Writes the
    exact same LinkedIn columns on the users row either path does, so
    get_stored_linkedin_context sees it as connected regardless of which
    side it was connected from.
    """
    normalized = _normalize_linkedin_url(body.linkedin_url)
    if normalized is None:
        raise HTTPException(status_code=400, detail="That doesn't look like a LinkedIn profile link")
    try:
        profile = await lookup_linkedin_profile(normalized, user_id=user.id)
    except LinkedInLookupUnavailable:
        # The providers didn't answer in time (wi_linkedin V3): retryable.
        raise HTTPException(status_code=503, detail="LinkedIn lookup is unavailable right now, try again in a minute") from None
    if not profile.found:
        raise HTTPException(status_code=422, detail="Couldn't find anything for that link")
    async with db_manager.session() as session:
        db_user = await signed_in_row(session, user)
        db_user.set_linkedin(profile.linkedin_url, profile.source, profile.raw_snippet, profile.model_dump(
            include={"name", "headline", "location", "work_experience", "education", "skills", "summary"}
        ))
        await session.flush()
        await session.refresh(db_user)
    return await get_workspace(request, db_user)


@router.post("/connectors/linkedin/disconnect", response_model=WorkspaceResponse)
async def disconnect_linkedin(request: Request, user: User = CurrentUser) -> WorkspaceResponse:
    """Mirrors the shape of disconnect_google/disconnect_sms above (same
    generic app_ui.py disconnectConnector(key) call, just a different
    key) - there's no live connection to flip a status on here, so this
    just clears the stored lookup off the user's row. get_stored_linkedin_context
    (wi_super_root/agent/connections/linkedin.py) then correctly reports
    nothing on file again, so the next career question re-prompts for a
    LinkedIn link instead of reusing stale data.
    """
    async with db_manager.session() as session:
        db_user = await signed_in_row(session, user)
        db_user.clear_linkedin()
        await session.flush()
    return await get_workspace(request, db_user)
