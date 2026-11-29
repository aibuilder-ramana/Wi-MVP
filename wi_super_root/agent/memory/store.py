"""Reading and writing what Wi remembers about a user (user_memories) -
docs/MEMORY_DESIGN.md layers 1 and 2.

    recall(user_id, message)    for every turn, no model call: the profile
                                and directives (always), plus at most
                                MATCHED_FACTS facts that match the message
    active(session, user_id)    everything Wi remembers now (about_me, forget)
    save(...)                   add a memory; one with the same key replaces
                                the old one (kept as history, not deleted)
    forget(session, ...)        delete memories and the history they replaced

What may be saved is decided before this (agent/memory/shape.py): only the
user's own words, never a secret, never email or calendar content.
"""
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import Select, delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import UserMemory
from wi_common.db.session import db_manager

logger = logging.getLogger("wi_super_root.agent.memory.store")

ALWAYS_KINDS = ("profile", "directive")
MATCHED_FACTS = 5
# Layer 1 is capped at ~400 tokens (MEMORY_DESIGN 4.1): about 1600 characters.
ALWAYS_CHARS = 1600
MAX_ALWAYS = 30          # profile + directive rows per user
MAX_FACTS = 200          # fact rows per user; the least useful retire first

# Any of the message's words (plainto_tsquery would need all of them).
_MATCH = text(
    "SELECT m.id FROM user_memories m, "
    "(SELECT replace(plainto_tsquery('english', :message)::text, '&', '|')::tsquery AS query) AS q "
    "WHERE m.user_id = :user_id AND m.kind = 'fact' AND m.valid_to IS NULL AND m.search @@ q.query "
    "ORDER BY ts_rank(m.search, q.query) * (1 + m.importance / 10.0) DESC, m.created_at DESC LIMIT :limit"
)


@dataclass(frozen=True)
class Recall:
    """What goes into this turn's prompt."""
    always: tuple[str, ...] = ()
    facts: tuple[str, ...] = ()
    has_more: bool = False           # facts exist that didn't match this message

    def text(self) -> str:
        lines = [f"- {m}" for m in (*self.always, *self.facts)]
        return "\n".join(lines)


@dataclass
class Saved:
    memory: UserMemory
    replaced: list[str] = field(default_factory=list)   # the texts it replaced


def _active(user_id: uuid.UUID) -> Select[tuple[UserMemory]]:
    return select(UserMemory).where(UserMemory.user_id == user_id, UserMemory.valid_to.is_(None))


async def active(session: AsyncSession, user_id: uuid.UUID) -> list[UserMemory]:
    """Everything Wi remembers now: profile, then directives, then facts,
    most important first."""
    order = func.array_position(text("ARRAY['profile','directive','fact']::varchar[]"), UserMemory.kind)
    rows = await session.execute(
        _active(user_id).order_by(order, UserMemory.importance.desc(), UserMemory.created_at)
    )
    return list(rows.scalars().all())


def _capped(texts: Sequence[str], limit: int = ALWAYS_CHARS) -> tuple[str, ...]:
    kept, used = [], 0
    for memory in texts:
        if used + len(memory) > limit:
            break
        kept.append(memory)
        used += len(memory) + 3
    return tuple(kept)


async def recall(user_id: uuid.UUID, message: str) -> Recall:
    """For this turn's prompt. Never raises: a failed read only means less
    context. Recalled facts are counted (P3 retires the never-used ones)."""
    try:
        async with db_manager.session() as session:
            always = (await session.execute(
                _active(user_id).where(UserMemory.kind.in_(ALWAYS_KINDS))
                .order_by(UserMemory.kind.desc(), UserMemory.importance.desc(), UserMemory.created_at)
            )).scalars().all()
            ids = [row[0] for row in (await session.execute(
                _MATCH, {"user_id": user_id, "message": message[:2000], "limit": MATCHED_FACTS},
            )).all()] if message.strip() else []
            facts: list[UserMemory] = []
            if ids:
                found = {m.id: m for m in (await session.execute(
                    select(UserMemory).where(UserMemory.id.in_(ids)))).scalars()}
                facts = [found[i] for i in ids if i in found]
                await session.execute(
                    update(UserMemory).where(UserMemory.id.in_(ids))
                    .values(last_recalled_at=datetime.now(UTC), recall_count=UserMemory.recall_count + 1)
                )
            total = (await session.execute(
                select(func.count()).select_from(UserMemory).where(
                    UserMemory.user_id == user_id, UserMemory.kind == "fact", UserMemory.valid_to.is_(None))
            )).scalar_one()
            await session.commit()
    except Exception:
        logger.warning("could not read the user's memories", exc_info=True)
        return Recall()
    return Recall(_capped([m.text for m in always]), tuple(m.text for m in facts), has_more=total > len(facts))


async def save(  # noqa: PLR0913 - one memory's fields
    session: AsyncSession, user_id: uuid.UUID, *, kind: str, text_: str, key: str | None,
    importance: int = 5, triggers: Sequence[str] = (), source: str = "explicit",
) -> Saved:
    """Add a memory. An active memory with the same key is replaced: it gets
    valid_to and superseded_by, and stays as history until forgotten. Over
    the per-user caps, the least important, least recalled memory of that
    layer retires (valid_to) first. The caller commits."""
    now = datetime.now(UTC)
    memory = UserMemory(
        id=uuid.uuid4(), user_id=user_id, kind=kind, text=text_[:300], key=key or None,
        importance=max(1, min(10, importance)), triggers=", ".join(t for t in triggers if t)[:300] or None,
        source=source, valid_from=now,
    )
    session.add(memory)
    await session.flush()            # the old rows point at it (superseded_by)
    replaced: list[str] = []
    if key:
        old = (await session.execute(
            _active(user_id).where(UserMemory.key == key, UserMemory.id != memory.id)
        )).scalars().all()
        for row in old:
            row.valid_to, row.superseded_by = now, memory.id
            replaced.append(row.text)
    await session.flush()
    await _retire_over_cap(session, user_id, kind, now)
    return Saved(memory, replaced)


async def _retire_over_cap(session: AsyncSession, user_id: uuid.UUID, kind: str, now: datetime) -> None:
    kinds = ALWAYS_KINDS if kind in ALWAYS_KINDS else ("fact",)
    cap = MAX_ALWAYS if kind in ALWAYS_KINDS else MAX_FACTS
    rows = (await session.execute(
        _active(user_id).where(UserMemory.kind.in_(kinds)).order_by(
            UserMemory.importance.desc(), UserMemory.recall_count.desc(), UserMemory.created_at.desc())
    )).scalars().all()
    for row in rows[cap:]:
        row.valid_to = now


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
