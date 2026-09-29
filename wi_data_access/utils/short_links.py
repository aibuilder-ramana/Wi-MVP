"""Shared create/resolve for ShortLink - used by wi_super_root (creates a
link when building a WhatsApp addendum) and wi_web_service (resolves one
at GET /w/{code}), so both stay on the exact same code shape rather than
two implementations quietly drifting apart.
"""
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import ShortLink
from ..models.short_link import generate_short_code


async def create_short_link(session: AsyncSession, target_url: str) -> str:
    for _ in range(5):
        code = generate_short_code()
        existing = await session.execute(select(ShortLink.id).where(ShortLink.code == code))
        if existing.scalar_one_or_none() is None:
            session.add(ShortLink(code=code, target_url=target_url))
            await session.flush()
            return code
    raise RuntimeError("Could not generate a unique short link code")


async def resolve_short_link(session: AsyncSession, code: str) -> Optional[str]:
    result = await session.execute(select(ShortLink.target_url).where(ShortLink.code == code))
    return result.scalar_one_or_none()
