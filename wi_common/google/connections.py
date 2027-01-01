"""Google consent flow for the user's GoogleConnection (S01 move).

Grants Gmail/Calendar access and records it as a GoogleConnection. Shared
by wi-web-service (the website's Google connect) and, later, the expert
server (expert Google sign-in). Moved here from
wi_web_service/auth/oauth.py; that module re-exports it for compatibility.
"""
import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import GoogleConnection, GoogleConnectionStatus, User
from wi_common.db.session import db_manager
from wi_common.google.oauth import GoogleOAuthManager, GoogleProfile
from wi_common.google.permissions import CALENDAR_WRITE, GMAIL_READ, GMAIL_SEND
from wi_common.security.encryption import TokenEncryption
from wi_common.utils.phone import generate_unique_invite_code

# Sources this service actually requests consent for today. Used to
# include contacts/tasks/documents/spreadsheets/presentations too,
# requested ahead of any connector using them so a future feature
# wouldn't need every user to reconnect - reverted 2026-10-25: Google's
# OAuth verification requires a written justification AND a demo video
# for every sensitive/restricted scope requested, and reviewers
# specifically flag scopes with no real functionality behind them as a
# rejection reason. Trimmed to just what's genuinely used
# (GoogleOAuthManager.SCOPES still has entries for the others - add a
# source back here if/when a real feature using it actually gets built,
# and justify/demo it at that point against real functionality).
AVAILABLE_SOURCES = ["gmail", "calendar"]

oauth_manager = GoogleOAuthManager()
encryption = TokenEncryption()


def generate_state() -> str:
    """A random, unguessable value the caller stores (e.g. in a cookie) and
    compares against what Google echoes back, to rule out CSRF."""
    return secrets.token_urlsafe(32)


def build_authorization_url(sources: list[str], redirect_uri: str, state: str) -> tuple[str, str]:
    """Returns (authorization_url, code_verifier) - the caller must hold
    onto code_verifier (e.g. in a short-lived cookie, same as state) and
    pass it to complete_connection, since PKCE requires the same verifier
    on both ends of the flow. See GoogleOAuthManager.get_authorization_url.

    Raises ValueError (same as the unknown-source case below, already
    caught by main.py's caller and turned into a 400) when
    FEATURE_GOOGLE_CONNECTORS_ENABLED is off (see
    wi_common.config.FeatureFlags) - the only on/off control that
    exists for the Google connect flow; AVAILABLE_SOURCES above is a
    hardcoded list, not itself config-driven.
    """
    if not get_data_access_settings().feature_flags.google_connectors_enabled:
        raise ValueError("Connecting a Google account is temporarily disabled.")
    unknown = set(sources) - set(AVAILABLE_SOURCES)
    if unknown:
        raise ValueError(f"Unknown source(s): {sorted(unknown)}")
    scopes = oauth_manager.get_required_scopes(sources)
    return oauth_manager.get_authorization_url(scopes, redirect_uri, state)


class DifferentGoogleAccount(ValueError):
    """A second identity cannot replace a current grant implicitly."""


ONE_ACCOUNT = ("Wi supports one Google account at a time. Choose your connected account "
               "or disconnect it in Connectors before switching.")


class IncompleteGrant(ValueError):
    """No usable offline access was returned. Keep any existing grant intact."""


class CalendarNotGranted(IncompleteGrant):
    """The expert declined permission to manage events for bookings."""


def require_booking_access(scopes: list[str]) -> None:
    if not CALENDAR_WRITE.intersection(scopes):
        raise CalendarNotGranted


def encrypt_grant(token: str | None) -> str:
    if not token or not token.strip():
        raise IncompleteGrant("Google didn't finish setting up access. Please reconnect to try again.")
    return encryption.encrypt({"refresh_token": token})


async def complete_connection(  # noqa: PLR0913 - the OAuth contract's arguments
    code: str,
    redirect_uri: str,
    sources: list[str],
    code_verifier: str | None = None,
    onboarding_user_id: uuid.UUID | None = None,
    merge_scopes: bool = False,
    *,
    require_calendar: bool = False,
) -> tuple[GoogleConnection, bool]:
    """Exchange the callback's code for tokens, then upsert the User and
    GoogleConnection rows. Returns (the created or updated connection,
    whether this Google account was newly connected - False for a
    reconnect of an already-linked account) - the caller uses the second
    value to decide whether to kick off an initial backfill.

    onboarding_user_id, when given, is the User row already created from a
    phone number collected earlier in onboarding (see wi_web_service.main's
    POST /onboarding/start) - Google gets attached to that existing
    identity instead of matching/creating by email. Falls back to the
    email-based lookup when absent, for any caller that lands here without
    having gone through the phone step first.

    merge_scopes keeps the scopes already granted on that same connection and
    adds the new ones. The expert Calendar flow (wi_expert) uses it: it asks
    only for calendar, and the expert's existing Gmail grant (the Wi agent's)
    must survive. The users' /connect/google flow leaves it off, as before.
    """
    scopes = oauth_manager.get_required_scopes(sources)
    token_data = await oauth_manager.exchange_code_for_tokens(code, redirect_uri, scopes, code_verifier)
    profile = token_data["profile"]

    if not profile.email_verified:
        raise ValueError("Google account email is not verified")

    # An incomplete booking grant must not replace the user's working credential.
    if require_calendar:
        require_booking_access(token_data["scopes"])
    encrypted_refresh_token = encrypt_grant(token_data["refresh_token"])

    async with db_manager.session() as session:
        user = await _find_or_create_user(
            session, profile.email, profile.name, profile.picture, onboarding_user_id,
        )
        connection, is_new = await _upsert_connection(
            session, user.id, profile, encrypted_refresh_token, token_data["scopes"], merge_scopes=merge_scopes,
        )
        apply_google_identity(user, profile.email, profile.name, profile.picture)
        await session.flush()
        await session.refresh(connection)

    return connection, is_new


async def _check_account(session: AsyncSession, user_id: uuid.UUID, subject: str) -> None:
    # Serialize even two FIRST connections. The partial unique index is the final guard.
    await session.execute(select(User.id).where(User.id == user_id).with_for_update())
    current = await session.scalars(select(GoogleConnection).where(
        GoogleConnection.user_id == user_id,
        GoogleConnection.status != GoogleConnectionStatus.DISCONNECTED,
    ).with_for_update())
    for row in current:
        if row.status == GoogleConnectionStatus.ERROR and row.disconnected_at is not None:
            raise IncompleteGrant("Wi is disconnecting Google. Please finish disconnecting before you reconnect.")
        if row.google_subject_id == subject:
            continue
        if not row.is_demo:
            raise DifferentGoogleAccount(ONE_ACCOUNT)
        # A historical preview is replaced by the first real account.
        row.status = GoogleConnectionStatus.DISCONNECTED
        row.disconnected_at = datetime.now(UTC)
        row.encrypted_refresh_token = ""
    await session.flush()


def apply_google_identity(user: User, email: str, name: str | None, picture: str | None) -> None:
    """What a Google connection tells the account, the same for the user app and the expert
    sign-up (owner, 2026-12-18: "Google authentication stays the same for both"): the email
    of the account connected most recently, its name, and its photo when Google has one."""
    user.email = email
    user.name = name or email.split("@")[0]
    if picture:
        user.avatar_url = picture


async def _find_or_create_user(
    session: AsyncSession, email: str, name: str | None, picture: str | None,
    onboarding_user_id: uuid.UUID | None = None,
) -> User:
    if onboarding_user_id is not None:
        result = await session.execute(select(User).where(User.id == onboarding_user_id))
        user = result.scalar_one_or_none()
        if user is not None:
            return user
        # Cookie pointed at a row that no longer exists (e.g. deleted
        # between onboarding and callback) - fall through to the normal
        # email-based path below rather than failing the whole connection.

    result = await session.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None:
        # No invited_by_id here deliberately: this is the "onboarding
        # cookie pointed at a deleted row" recovery path, not a real
        # invite-flow signup - see wi_web_service.auth.invites for where
        # the invite cap/code is actually enforced (the phone+OTP /login
        # flow this path can't reach).
        user = User(
            email=email, name=name or email.split("@")[0], avatar_url=picture,
            invite_code=await generate_unique_invite_code(session),
        )
        session.add(user)
        await session.flush()
    return user


async def _upsert_connection(  # noqa: PLR0913 - one row, every field it needs
    session: AsyncSession,
    user_id: uuid.UUID,
    profile: GoogleProfile,
    encrypted_refresh_token: str,
    granted_scopes: list[str],
    *,
    merge_scopes: bool = False,
) -> tuple[GoogleConnection, bool]:
    """The user's GoogleConnection for this Google account (`profile`: its
    stable subject_id, email and name), created or refreshed; and whether it is new."""
    google_subject_id, google_email, display_name = profile.subject_id, profile.email, profile.name
    await _check_account(session, user_id, google_subject_id)
    # Gmail addresses are case-insensitive.  Persist one canonical form so a
    # Pub/Sub emailAddress can always map back to the connection.
    google_email = google_email.strip().casefold()
    result = await session.execute(
        select(GoogleConnection).where(
            GoogleConnection.user_id == user_id,
            GoogleConnection.google_subject_id == google_subject_id,
        )
    )
    connection = result.scalar_one_or_none()
    is_new = connection is None
    if connection is None:
        connection = GoogleConnection(
            user_id=user_id,
            google_subject_id=google_subject_id,
            google_email=google_email,
            encrypted_refresh_token=encrypted_refresh_token,
        )
        session.add(connection)
    else:
        # Calendar-only consent may keep the Gmail scopes of the same
        # active grant. Full consent replaces permissions, and a disconnected
        # or invalid grant can never vouch for a new credential.
        if merge_scopes and connection.status == GoogleConnectionStatus.ACTIVE:
            gmail = (GMAIL_READ | GMAIL_SEND).intersection(connection.granted_scopes or [])
            granted_scopes = [*granted_scopes, *gmail]
        connection.encrypted_refresh_token = encrypted_refresh_token

    # Refresh this even on reconnect: Google remains authoritative for the
    # address attached to the stable subject id.
    connection.google_email = google_email
    connection.display_name = display_name
    connection.granted_scopes = sorted(set(granted_scopes))
    connection.disconnected_at = None
    connection.status = GoogleConnectionStatus.ACTIVE
    return connection, is_new
