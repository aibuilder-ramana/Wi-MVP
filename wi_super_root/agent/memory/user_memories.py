"""memory.md - the long-term facts Wi remembers about a user's life
(user_memories): "Daughter Anya is 7", "Anniversary is 3 March".

There can be many, so only the ones that match the message go into a
prompt (at most MATCHED, found by keyword, no model call). Saved when the
user says "remember..." (the remember tool) and, later, by the nightly job
from the day's conversation (P3).

    recall(user_id, message)    for this turn's prompt
    active(session, user_id)    every memory now (about_me, forget)
    save(...)                   add one; the same key replaces the old one,
                                which is kept as history
    forget(session, ...)        delete memories and the history they replaced
    ends_at(until, tz)          when a short-term memory ends

Short-term memories ("In Delhi until Fri 12 Dec") carry expires_at, the
end of their last day in the user's time zone. After it, recall, active
and about_me no longer see them, and the retention sweep deletes them.
A short-term memory never replaces a lasting one with the same key.

What may be saved is decided first (agent/memory/save_checks.py): only the
user's own words, never a secret, never email or calendar content.
"""
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Select, delete, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import UserMemory
from wi_common.db.session import db_manager
from wi_common.utils.timezones import valid_timezone

logger = logging.getLogger("wi_super_root.agent.memory.user_memories")

MATCHED = 5
MAX_MEMORIES = 200       # per user; the least useful retire first

# Any of the message's words (plainto_tsquery would need all of them).
_MATCH = text(
    "SELECT m.id FROM user_memories m, "
    "(SELECT replace(plainto_tsquery('english', :message)::text, '&', '|')::tsquery AS query) AS q "
    "WHERE m.user_id = :user_id AND m.valid_to IS NULL AND (m.expires_at IS NULL OR m.expires_at > now()) "
    "AND m.search @@ q.query "
    "ORDER BY ts_rank(m.search, q.query) * (1 + m.importance / 10.0) DESC, m.created_at DESC LIMIT :limit"
)


@dataclass(frozen=True)
class Recall:
    """The memories that match this message."""
    texts: tuple[str, ...] = ()
    has_more: bool = False           # memories exist that didn't match

    def text(self) -> str:
        return "\n".join(f"- {m}" for m in self.texts)


def prompt_section(recall: Recall) -> str:
    """For the agent's prompt; "" when nothing matched."""
    if not recall.texts:
        return ""
    more = (" You remember more than this; for \"what do you remember about me\" call about_me."
            if recall.has_more else "")
    return (f"\n\nWhat you remember about the user that may matter here (their own words, from earlier "
            f"chats):\n{recall.text()}\nUse it where it helps, without repeating it back to them unasked.{more}")


@dataclass
class Saved:
    memory: UserMemory
    replaced: list[str] = field(default_factory=list)   # the texts it replaced


_NOT_EXPIRED = or_(UserMemory.expires_at.is_(None), UserMemory.expires_at > func.now())


def _active(user_id: uuid.UUID) -> Select[Any]:
    return select(UserMemory).where(UserMemory.user_id == user_id, UserMemory.valid_to.is_(None), _NOT_EXPIRED)


def ends_at(until: date, tz_name: str | None) -> datetime:
    """The end of `until` in the user's time zone (midnight after it)."""
    zone = ZoneInfo(tz_name) if tz_name and valid_timezone(tz_name) else UTC
    return datetime.combine(until + timedelta(days=1), time(), tzinfo=zone).astimezone(UTC)


async def active(session: AsyncSession, user_id: uuid.UUID) -> list[UserMemory]:
    """Every memory now, most important first."""
    rows = await session.execute(_active(user_id).order_by(UserMemory.importance.desc(), UserMemory.created_at))
    return list(rows.scalars().all())


async def recall(user_id: uuid.UUID, message: str) -> Recall:
    """The memories that match `message`. Never raises: a failed read only
    means less context. Recalled memories are counted (the nightly job
    retires the never-used ones)."""
    if not message.strip():
        return Recall()
    try:
        async with db_manager.session() as session:
            ids = [row[0] for row in (await session.execute(
                _MATCH, {"user_id": user_id, "message": message[:2000], "limit": MATCHED},
            )).all()]
            found: dict[uuid.UUID, UserMemory] = {}
            if ids:
                found = {m.id: m for m in (await session.execute(
                    select(UserMemory).where(UserMemory.id.in_(ids)))).scalars()}
                await session.execute(
                    update(UserMemory).where(UserMemory.id.in_(ids))
                    .values(last_recalled_at=datetime.now(UTC), recall_count=UserMemory.recall_count + 1)
                )
            total = (await session.execute(
                select(func.count()).select_from(UserMemory)
                .where(UserMemory.user_id == user_id, UserMemory.valid_to.is_(None), _NOT_EXPIRED)
            )).scalar_one()
            await session.commit()
    except Exception:
        logger.warning("could not read the user's memories", exc_info=True)
        return Recall()
    texts = tuple(found[i].text for i in ids if i in found)
    return Recall(texts, has_more=total > len(texts))


async def save(  # noqa: PLR0913 - one memory's fields
    session: AsyncSession, user_id: uuid.UUID, *, text_: str, key: str | None,
    importance: int = 5, triggers: Sequence[str] = (), source: str = "explicit",
    expires_at: datetime | None = None, source_ref: str | None = None,
) -> Saved:
    """Add a memory. An active memory with the same key is replaced: it gets
    valid_to and superseded_by, and stays as history until forgotten - but a
    short-term one (expires_at) replaces only short-term ones, so "in Delhi
    till Friday" never ends a lasting memory. Over MAX_MEMORIES, the least
    important, least recalled one retires. source_ref: what it came from
    (models/memory.py). The caller commits."""
    now = datetime.now(UTC)
    memory = UserMemory(
        id=uuid.uuid4(), user_id=user_id, text=text_[:300], key=key or None,
        importance=max(1, min(10, importance)), triggers=", ".join(t for t in triggers if t)[:300] or None,
        source=source, source_ref=source_ref, valid_from=now, expires_at=expires_at,
    )
    session.add(memory)
    await session.flush()            # the old rows point at it (superseded_by)
    replaced: list[str] = []
    if key:
        same_key = _active(user_id).where(UserMemory.key == key, UserMemory.id != memory.id)
        if expires_at is not None:
            same_key = same_key.where(UserMemory.expires_at.is_not(None))
        old = (await session.execute(same_key)).scalars().all()
        for row in old:
            row.valid_to, row.superseded_by = now, memory.id
            replaced.append(row.text)
        await session.flush()
    rows = (await session.execute(_active(user_id).order_by(
        UserMemory.importance.desc(), UserMemory.recall_count.desc(), UserMemory.created_at.desc()))).scalars().all()
    for row in rows[MAX_MEMORIES:]:
        row.valid_to = now
    return Saved(memory, replaced)


async def forget(session: AsyncSession, user_id: uuid.UUID, memory_ids: Sequence[uuid.UUID]) -> int:
    """Delete these memories and every older version they replaced (the
    user asked Wi to forget it, so no history of it is kept). Only this
    user's rows. Returns how many active memories were forgotten. The
    caller commits."""
    targets = set(memory_ids)
    active_count = len((await session.execute(
        _active(user_id).where(UserMemory.id.in_(targets)))).scalars().all()) if targets else 0
    frontier = set(targets)
    while frontier:
        older = set((await session.execute(
            select(UserMemory.id).where(UserMemory.user_id == user_id, UserMemory.superseded_by.in_(frontier))
        )).scalars().all()) - targets
        targets |= older
        frontier = older
    if targets:
        await session.execute(delete(UserMemory).where(UserMemory.user_id == user_id, UserMemory.id.in_(targets)))
    return active_count
