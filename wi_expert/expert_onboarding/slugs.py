"""An expert's public address by name (owner, 2026-12-18): /experts/p/gourav-singal. A name
someone already has gets the next number: gourav-singal-2, gourav-singal-3. Set once, when the
sign-up finishes; a later name change keeps it, so links already shared keep working."""
import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Expert

MAX_LENGTH = 60


def base_slug(first: str | None, last: str | None) -> str:
    """"Gourav Singal" -> "gourav-singal"; accents dropped ("José" -> "jose"); "expert" when empty."""
    text = unicodedata.normalize("NFKD", f"{first or ''} {last or ''}").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:MAX_LENGTH].strip("-") or "expert"


async def assign(session: AsyncSession, expert: Expert) -> str:
    """The expert's slug, picking one the first time (the first free of base, base-2, ...)."""
    if expert.public_slug:
        return expert.public_slug
    base = base_slug(expert.first_name, expert.last_name)
    taken = set((await session.execute(
        select(Expert.public_slug).where(Expert.public_slug.like(f"{base}%"), Expert.id != expert.id)
    )).scalars())
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    expert.public_slug = slug
    return slug
