"""Assign the bare handle used by ``/experts/@handle``, once, when sign-up
finishes: the first free of name, name-2, name-3... (wi_common.expert_handles).
Kept when the name changes later, so shared links keep working."""

from sqlalchemy import exists, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Expert
from wi_common.expert_handles import base_handle, handle_candidates

# Every writer takes the same transaction-scoped lock, so two experts with the
# same name finishing at once can't both pick it. Assignment is rare (once per
# expert); the unique constraint on public_slug stays the final guard.
_ALLOCATOR_LOCK = 8_947_321_009_119


async def assign(session: AsyncSession, expert: Expert) -> str:
    if expert.public_slug:
        return expert.public_slug
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _ALLOCATOR_LOCK})
    for candidate in handle_candidates(base_handle(expert.first_name, expert.last_name)):
        # One indexed equality check per candidate; usually only the first runs.
        taken = await session.scalar(select(exists().where(Expert.public_slug == candidate, Expert.id != expert.id)))
        if not taken:
            expert.public_slug = candidate
            await session.flush()
            return candidate
    raise RuntimeError("no public expert handle is available")
