"""Google consent flow: grants a user's Gmail/Calendar read access and
records it as a GoogleConnection. This is the "signup/login with Google"
and "connect a source" step from the architecture diagram - Google is the
only identity provider, so granting the first connection also creates the
User row.
"""
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

import httpx
from sqlalchemy import select

from wi_data_access.auth import GoogleOAuthManager
from wi_data_access.config import get_settings
from wi_data_access.models import GoogleConnection, GoogleConnectionStatus, User
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.encryption import TokenEncryption

# Sources this service knows how to request consent for. Matches
# GoogleOAuthManager.SCOPES's keys, minus 'drive' (not surfaced yet - no
# connector/processor reads it end-to-end).
AVAILABLE_SOURCES = ["gmail", "calendar"]

oauth_manager = GoogleOAuthManager()
encryption = TokenEncryption()
logger = logging.getLogger(__name__)


def generate_state() -> str:
    """A random, unguessable value the caller stores (e.g. in a cookie) and
    compares against what Google echoes back, to rule out CSRF."""
    return secrets.token_urlsafe(32)


def build_authorization_url(sources: List[str], redirect_uri: str, state: str) -> Tuple[str, str]:
    """Returns (authorization_url, code_verifier) - the caller must hold
    onto code_verifier (e.g. in a short-lived cookie, same as state) and
    pass it to complete_connection, since PKCE requires the same verifier
    on both ends of the flow. See GoogleOAuthManager.get_authorization_url.
    """
    unknown = set(sources) - set(AVAILABLE_SOURCES)
    if unknown:
        raise ValueError(f"Unknown source(s): {sorted(unknown)}")
    scopes = oauth_manager.get_required_scopes(sources)
    return oauth_manager.get_authorization_url(scopes, redirect_uri, state)


async def complete_connection(
    code: str,
    redirect_uri: str,
    sources: List[str],
    code_verifier: Optional[str] = None,
    onboarding_user_id: Optional[uuid.UUID] = None,
) -> GoogleConnection:
    """Exchange the callback's code for tokens, then upsert the User and
    GoogleConnection rows. Returns the (created or updated) connection.

    onboarding_user_id, when given, is the User row already created from a
    phone number collected earlier in onboarding (see wi_web_service.main's
    POST /onboarding/start) - Google gets attached to that existing
    identity instead of matching/creating by email. Falls back to the
    email-based lookup when absent, for any caller that lands here without
    having gone through the phone step first.
    """
    scopes = oauth_manager.get_required_scopes(sources)
    token_data = await oauth_manager.exchange_code_for_tokens(code, redirect_uri, scopes, code_verifier)
    profile = token_data["profile"]

    if not profile.email_verified:
        raise ValueError("Google account email is not verified")

    encrypted_refresh_token = encryption.encrypt({"refresh_token": token_data["refresh_token"]})

    async with db_manager.session() as session:
        user = await _find_or_create_user(session, profile.email, profile.name, onboarding_user_id)
        connection = await _upsert_connection(
            session, user.id, profile.subject_id, profile.email,
            profile.name, encrypted_refresh_token, token_data["scopes"],
        )
        await session.flush()
        await session.refresh(connection)

    # The sources just granted (not necessarily everything on the
    # connection, if this was a re-consent adding one more source) are
    # ready to backfill now - ask wi_ingestion to start one, directly over
    # HTTP (no queue in between: wi_ingestion runs it via BackgroundTasks
    # and this call returns as soon as it's accepted, not once it finishes).
    #
    # This is the boundary that resolves "now" - wi_ingestion's pipeline
    # only ever sees the resulting absolute dates, never computes a window
    # itself. A failure to reach wi_ingestion here doesn't fail the
    # connection itself (it's already durably saved above) - the next
    # scheduled sweep (run_due_syncs, every few hours) will pick this
    # connection up regardless.
    to_date = datetime.now(timezone.utc)
    from_date = to_date - timedelta(days=get_settings().ingestion.default_full_sync_days)
    pipeline_url = get_settings().ingestion.pipeline_url
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            for source in sources:
                await client.post(
                    f"{pipeline_url}/sync/full",
                    json={
                        "user_id": str(user.id),
                        "connector_types": [source],
                        "from_date": from_date.isoformat(),
                        "to_date": to_date.isoformat(),
                    },
                )
    except httpx.HTTPError:
        logger.warning(
            "could not reach wi_ingestion to trigger backfill for user=%s - "
            "the next scheduled sweep will pick it up", user.id, exc_info=True,
        )

    return connection


async def _find_or_create_user(
    session, email: str, name: Optional[str], onboarding_user_id: Optional[uuid.UUID] = None
) -> User:
    if onboarding_user_id is not None:
        result = await session.execute(select(User).where(User.id == onboarding_user_id))
        user = result.scalar_one_or_none()
        if user is not None:
            if not user.email:
                user.email = email
            if not user.name:
                user.name = name or email.split("@")[0]
            return user
        # Cookie pointed at a row that no longer exists (e.g. deleted
        # between onboarding and callback) - fall through to the normal
        # email-based path below rather than failing the whole connection.

    result = await session.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None:
        user = User(email=email, name=name or email.split("@")[0])
        session.add(user)
        await session.flush()
    return user


async def _upsert_connection(
    session,
    user_id,
    google_subject_id: str,
    google_email: str,
    display_name: Optional[str],
    encrypted_refresh_token: str,
    granted_scopes: List[str],
) -> GoogleConnection:
    result = await session.execute(
        select(GoogleConnection).where(
            GoogleConnection.user_id == user_id,
            GoogleConnection.google_subject_id == google_subject_id,
        )
    )
    connection = result.scalar_one_or_none()
    if connection is None:
        connection = GoogleConnection(
            user_id=user_id,
            google_subject_id=google_subject_id,
            google_email=google_email,
            encrypted_refresh_token=encrypted_refresh_token,
        )
        session.add(connection)
    else:
        # Re-consent (e.g. adding a source): merge rather than drop scopes
        # already granted in an earlier pass.
        granted_scopes = sorted(set(connection.granted_scopes) | set(granted_scopes))
        connection.encrypted_refresh_token = encrypted_refresh_token

    connection.display_name = display_name
    connection.granted_scopes = granted_scopes
    connection.status = GoogleConnectionStatus.ACTIVE
    return connection
