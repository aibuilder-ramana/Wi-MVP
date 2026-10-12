"""wi_web_service's demo-account actions - cloning the shared demo Google
account onto a signed-in user, and the page that offers that choice
before OAuth. Moved out of wi_web_service/api/workspace.py and
wi_web_service/main.py 2026-10-12, alongside every other demo-account-
specific file - everything else about workspace/page rendering
(get_workspace, set_contact_channel, disconnect_google, the SMS
connector) stays in wi_web_service itself, since those apply to every
account and aren't demo-specific actions.

Registered as its own router, included into wi_web_service's app
alongside the core ones (see wi_web_service/main.py) - no router-level
prefix, since this mixes a plain page route (/connect/google/choose) and
an /api one (/api/connectors/google/connect-demo), each given its full
path explicitly instead.

Calls back into wi_web_service.api.workspace.get_workspace to build the
final response after cloning, and wi_web_service.app_ui/auth.session/
config for the shared presentation/auth/settings helpers every other
wi_web_service page and endpoint also uses - the same "demo calls back
into core on purpose where the feature genuinely needs it" pattern
already used in demo/wi_super_root_demo/dispatch.py.
"""
import logging
import uuid

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import HTMLResponse

from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import GoogleConnection, GoogleConnectionStatus, User
from wi_data_access.utils.database import db_manager
from sqlalchemy import select

from wi_web_service.api.workspace import WorkspaceResponse, get_workspace
from wi_web_service.auth.session import CurrentUser
from wi_web_service.config import get_settings

from ..app_ui import render_google_choose_page

router = APIRouter(tags=["workspace-demo"])
logger = logging.getLogger("wi_web_service")


@router.get("/connect/google/choose", response_class=HTMLResponse)
async def google_choose_page(user: User = CurrentUser):
    """Reached from /workspace's "Connect" button (see app_ui.py's
    connectorRow's demoAvailable branch) instead of going straight to
    /connect/google - the demo option needs its own step since picking it
    skips OAuth entirely (see connect_demo_google below).
    """
    return render_google_choose_page()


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


@router.post("/api/connectors/google/connect-demo", response_model=WorkspaceResponse)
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
