"""The user's primary Google account (users.google_sub, users.email).

A Wi account has at most one primary Google account: the one the user signs
in with on the website. Its other Google accounts are GoogleConnection rows
(Gmail and Calendar access). One Google account is primary for at most one
Wi account.

- claim_primary: the first Google account a user signs in with or connects
  becomes primary, unless it is already another account's primary.
- make_primary: the user picks another of their connected Google accounts.

The account's email follows its primary Google account, but is never taken
from another Wi account (it is unique): then it stays as it was.
"""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import User, UserStatus


class PrimaryTaken(Exception):
    """That Google account is another Wi account's primary."""


async def primary_owner(session: AsyncSession, subject_id: str) -> User | None:
    """The (live) Wi account whose primary Google account this is."""
    found: User | None = (await session.execute(
        select(User).where(User.google_sub == subject_id, User.status != UserStatus.DELETED)
    )).scalars().first()
    return found


async def _take_email(session: AsyncSession, user: User, email: str | None) -> None:
    email = (email or "").strip().casefold()[:320]
    if not email or (user.email or "").casefold() == email:
        return
    other = (await session.execute(
        select(User.id).where(func.lower(User.email) == email, User.id != user.id)
    )).first()
    if other is None:
        user.email = email


async def claim_primary(session: AsyncSession, user: User, subject_id: str, email: str | None) -> bool:
    """Makes this Google account the user's primary when they have none yet
    and it is nobody else's; True when it is (now) their primary."""
    if user.google_sub == subject_id:
        if not user.email:
            await _take_email(session, user, email)
        return True
    if user.google_sub is not None:
        return False
    owner = await primary_owner(session, subject_id)
    if owner is not None and owner.id != user.id:
        return False
    user.google_sub = subject_id
    await _take_email(session, user, email)
    return True


async def make_primary(session: AsyncSession, user: User, subject_id: str, email: str) -> None:
    """The user's choice: this (connected) Google account becomes primary.
    PrimaryTaken when it is another Wi account's primary."""
    owner = await primary_owner(session, subject_id)
    if owner is not None and owner.id != user.id:
        raise PrimaryTaken(subject_id)
    user.google_sub = subject_id
    await _take_email(session, user, email)
