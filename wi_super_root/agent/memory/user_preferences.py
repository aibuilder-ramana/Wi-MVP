"""preferences.md - how Wi should treat a user (user_preferences): "Reply in
Hindi", "Keep answers short", "Call me Raj", "Vegetarian".

A preference changes how Wi answers every time, so all of them go into
every prompt (capped at MAX_CHARS, ~400 tokens). One row per key: a new
"language" preference overwrites the old one. Saved when the user states
one (the remember tool); the common place for every preference, so no
feature keeps its own (reminder settings move here from nudge_preferences
in the preferences PR).

    load(user_id)              for this turn's prompt
    active(session, user_id)   every preference (about_me, forget)
    save(...)                  set one; returns the text it replaced
    forget(session, ...)       delete some
"""
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import UserPreference
from wi_common.db.session import db_manager

logger = logging.getLogger("wi_super_root.agent.memory.user_preferences")

MAX_PREFERENCES = 30
MAX_CHARS = 1600         # ~400 tokens in every prompt


async def active(session: AsyncSession, user_id: uuid.UUID) -> list[UserPreference]:
    rows = await session.execute(
        select(UserPreference).where(UserPreference.user_id == user_id).order_by(UserPreference.created_at)
    )
    return list(rows.scalars().all())


def capped(texts: Sequence[str], limit: int = MAX_CHARS) -> tuple[str, ...]:
    kept, used = [], 0
    for text in texts:
        if used + len(text) > limit:
            break
        kept.append(text)
        used += len(text) + 3
    return tuple(kept)


async def load(user_id: uuid.UUID) -> tuple[str, ...]:
    """Every preference, for this turn's prompt. Never raises: a failed
    read only means less context."""
    try:
        async with db_manager.session() as session:
            return capped([p.text for p in await active(session, user_id)])
    except Exception:
        logger.warning("could not read the user's preferences", exc_info=True)
        return ()


def prompt_section(texts: Sequence[str]) -> str:
    """For the agent's prompt; "" when there are none."""
    if not texts:
        return ""
    lines = "\n".join(f"- {t}" for t in texts)
    return (f"\n\nHow the user wants you to treat them (their preferences, in their own words):\n{lines}\n"
            "Follow these in every reply unless they ask otherwise this time.")


async def save(  # noqa: PLR0913 - one preference's fields
    session: AsyncSession, user_id: uuid.UUID, *, key: str, text_: str, source: str = "explicit",
    source_ref: str | None = None,
) -> str | None:
    """Set the preference for `key`; returns the text it replaced, if any.
    source_ref: what it came from (models/memory.py). Past MAX_PREFERENCES,
    the oldest one goes. The caller commits."""
    existing = (await session.execute(
        select(UserPreference).where(UserPreference.user_id == user_id, UserPreference.key == key)
    )).scalar_one_or_none()
    if existing is not None:
        old = existing.text
        existing.text, existing.source, existing.updated_at = text_[:300], source, datetime.now(UTC)
        existing.source_ref = source_ref
        return old if old != existing.text else None
    session.add(UserPreference(user_id=user_id, key=key, text=text_[:300], source=source, source_ref=source_ref))
    await session.flush()
    rows = await active(session, user_id)
    for row in rows[:-MAX_PREFERENCES] if len(rows) > MAX_PREFERENCES else []:
        await session.delete(row)
    return None


async def forget(session: AsyncSession, user_id: uuid.UUID, preference_ids: Sequence[uuid.UUID]) -> int:
    """Delete these preferences (only this user's). The caller commits."""
    if not preference_ids:
        return 0
    result = await session.execute(
        delete(UserPreference).where(UserPreference.user_id == user_id, UserPreference.id.in_(list(preference_ids)))
    )
    return int(getattr(result, "rowcount", 0) or 0)
