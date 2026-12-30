"""Transitions shared by every consumer of a Google grant."""
import uuid

from sqlalchemy import update

from wi_common.db.models import GoogleConnection, GoogleConnectionStatus
from wi_common.db.session import db_manager
from wi_common.telemetry import get_meter

_reauth = get_meter("wi.google").create_counter("wi.google.reauth_required", unit="{transition}")


async def mark_invalid_grant(connection_id: uuid.UUID, failed_token: str) -> bool:
    """Atomic comparison with the credential used by this request, including across reconnects."""
    async with db_manager.session() as session:
        result = await session.execute(
            update(GoogleConnection).where(
                GoogleConnection.id == connection_id,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
                GoogleConnection.encrypted_refresh_token == failed_token,
            ).values(status=GoogleConnectionStatus.REAUTH_REQUIRED).returning(GoogleConnection.id)
        )
        changed = result.scalar_one_or_none() is not None
    if changed:
        _reauth.add(1)
    return changed
