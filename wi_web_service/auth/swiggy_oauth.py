"""Swiggy Builders Club consent flow: grants a user's real Swiggy
account (search/cart/order/track food on their behalf) and records it
as a SwiggyConnection. Mirrors auth/oauth.py's Google flow, minus the
identity-provider parts - Swiggy never creates a User row, it only ever
attaches to one that already exists (same restriction Google's
`onboarding_user_id` path models, just unconditional here since there's
no email-based fallback to fall back to).
"""
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import SwiggyConnection, SwiggyConnectionStatus
from wi_common.db.session import db_manager
from wi_common.security.encryption import TokenEncryption
from wi_common.swiggy import SwiggyOAuthManager

oauth_manager = SwiggyOAuthManager()
encryption = TokenEncryption()


def generate_state() -> str:
    from wi_common.swiggy.oauth import generate_state as _generate_state
    return _generate_state()


def build_authorization_url(redirect_uri: str, state: str) -> tuple[str, str]:
    """Returns (authorization_url, code_verifier) - see SwiggyOAuthManager.
    Raises ValueError (caught by main.py, turned into a 400) when
    FEATURE_SWIGGY_CONNECTORS_ENABLED is off for this phone number.
    """
    if not get_data_access_settings().feature_flags.swiggy_connectors_enabled:
        raise ValueError("Connecting a Swiggy account is not available yet.")
    return oauth_manager.get_authorization_url(redirect_uri, state)


async def complete_connection(
    code: str, redirect_uri: str, code_verifier: str, user_id: uuid.UUID,
) -> SwiggyConnection:
    """Exchange the callback's code for tokens and upsert this user's
    SwiggyConnection. Unlike Google, there's no separate identity to
    verify first - a successful token exchange against a real Swiggy
    session is itself the proof of which Swiggy account was connected;
    Swiggy's MCP tools never need to be told which Swiggy account they're
    calling as, only which Wi user they're acting on behalf of.
    """
    tokens = await oauth_manager.exchange_code_for_tokens(code, redirect_uri, code_verifier)
    encrypted_access_token = encryption.encrypt({"access_token": tokens.access_token})
    encrypted_refresh_token = encryption.encrypt({"refresh_token": tokens.refresh_token})

    async with db_manager.session() as session:
        result = await session.execute(
            select(SwiggyConnection).where(SwiggyConnection.user_id == user_id)
        )
        connection = result.scalar_one_or_none()
        if connection is None:
            connection = SwiggyConnection(user_id=user_id)
            session.add(connection)
        connection.encrypted_access_token = encrypted_access_token
        connection.encrypted_refresh_token = encrypted_refresh_token
        connection.access_token_expires_at = tokens.expires_at
        connection.granted_scopes = sorted(tokens.scope.split())
        connection.status = SwiggyConnectionStatus.ACTIVE
        connection.last_token_refresh_at = datetime.now(UTC)
        await session.flush()
        await session.refresh(connection)

    return connection
