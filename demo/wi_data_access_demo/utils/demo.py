"""One shared way to tell whether an account is a demo account, used by
both wi_super_root (choosing the mock vs real answer/recommendation
pipeline) and wi_web_service (the /api/workspace display, Circle
Intelligence's account resolution) - having each of those independently
re-derive the same fact is exactly how they'd quietly drift out of sync
with each other (found live: wi_web_service's own workspace.py computed
"is demo" via a string-compare against a configured email address,
which disagreed with the real GoogleConnection.is_demo column whenever
that config value and the column itself weren't both kept in lockstep).
Moved out of wi_data_access/utils/ into this standalone demo/ package
2026-10-12, alongside every other demo-account-specific file.
"""
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_data_access.models import GoogleConnection, GoogleConnectionStatus
from wi_data_access.utils.database import db_manager


async def is_demo_connection(session: AsyncSession, user_id: uuid.UUID) -> bool:
    """True iff this user's currently-active Google connection is the
    cloned demo identity (see google_connection.py's is_demo docstring).
    Takes an already-open session - most callers have one open for other
    queries in the same request already, so this avoids a second DB
    round-trip. Use is_demo_user below when no session is already open.
    """
    value = (await session.execute(
        select(GoogleConnection.is_demo)
        .where(
            GoogleConnection.user_id == user_id,
            GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
        )
        .limit(1)
    )).scalar_one_or_none()
    return bool(value)


async def is_demo_user(user_id: uuid.UUID) -> bool:
    """Convenience wrapper for a caller with no session already open -
    see is_demo_connection for the actual check and for callers that do
    have one.
    """
    async with db_manager.session() as session:
        return await is_demo_connection(session, user_id)


async def has_connected_google(user_id: uuid.UUID) -> bool:
    """True iff this user has ANY active Google connection at all, demo
    or real - the dividing line between "signed up but hasn't connected
    Google yet" (a real User row exists, so not_linked_message's "you
    haven't signed up at all" is the wrong message) and "connected, now
    route by is_demo_user." A signed-up-but-not-connected user querying
    over WhatsApp otherwise silently fell through to the real answer
    pipeline against an empty/nonexistent graph, getting a generic
    "I don't have information about that" instead of being told what to
    actually do.
    """
    async with db_manager.session() as session:
        value = (await session.execute(
            select(GoogleConnection.id)
            .where(
                GoogleConnection.user_id == user_id,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
            .limit(1)
        )).scalar_one_or_none()
    return value is not None
