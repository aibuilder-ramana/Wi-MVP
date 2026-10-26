"""Short-lived, single-use tokens that let a WhatsApp-first user connect
Google without OTP - see WhatsAppConnectToken's own docstring
(models/operational.py) for the full mechanism and why it's a separate,
non-demo table from WhatsAppLinkCode.
"""
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import WhatsAppConnectToken


async def create_whatsapp_connect_token(
    session: AsyncSession, user_id: uuid.UUID, ttl_minutes: int = 30,
) -> str:
    """token_urlsafe(32) - long enough that, unlike WhatsAppLinkCode's
    short 8-hex code (meant to be typed back into a chat), no
    collision-retry loop against the DB's unique constraint is needed.
    """
    token = secrets.token_urlsafe(32)
    session.add(WhatsAppConnectToken(
        user_id=user_id, token=token,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes),
    ))
    await session.flush()
    return token
