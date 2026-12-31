"""Folding one Wi account into another, and clearing out old guest accounts.

Merging happens when the website learns that two accounts are one person:

- a guest (the free messages before signing up) signs in with a WhatsApp
  number (or Google account) that already has a Wi account: the guest folds
  into it, and its web chat continues the account's latest web chat (owner,
  2026-12-16: the free messages are appended, never a separate chat);
- a Google-signed-in account registers a WhatsApp number that already has a
  Wi account (someone who used Wi on WhatsApp first): the Google account
  folds into the WhatsApp one, which keeps its number, reminders and history.

merge(from, into):

1. The conversation: the words of `from`'s thread (the user's and Wi's,
   with their times) are added at the end of `into`'s thread. A guest's web
   chats are added the same way to the end of `into`'s latest web chat, and
   then removed (_fold_guest_web_chats); `into` without a web chat simply
   takes them over (step 2).
2. The rows: every row that points at `from` through a foreign key to
   users.id is moved to `into`. A row that would collide with one `into`
   already has (a unique constraint) stays behind and goes with `from`.
3. The identity: `from`'s email (its Google sign-in), name, picture, time
   zone and location fill whatever `into` is missing.
4. `from` is deleted everywhere (internal_api.delete_account_everywhere).

Guest accounts are created by wi_web_service on a visitor's first message
and marked preferences.guest; one left alone for GUEST_IDLE_DAYS is deleted
by sweep_guests (run by the chat retention sweep).
"""
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from langchain_core.messages import BaseMessage
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from wi_common import credits
from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_super_root.agent.graph import append_to_thread
from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.agent.memory.chat import search as chat_search
from wi_super_root.agent.memory.chat import threads
from wi_super_root.agent.memory.chat import window as memory_context
from wi_super_root.agent.memory.chat.checkpoints import get_checkpointer

logger = logging.getLogger("wi_super_root.accounts")

GUEST_IDLE_DAYS = 7
_COPIED_FIELDS = ("name", "avatar_url", "timezone", "timezone_source", "location_area", "location_city",
                  "location_country", "location_updated_at")

# Every (table, column) with a foreign key to users.id.
_USER_FOREIGN_KEYS = text("""
    SELECT c.conrelid::regclass::text AS tbl, a.attname AS col
    FROM pg_constraint c
    JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
    WHERE c.contype = 'f' AND c.confrelid = 'users'::regclass
    ORDER BY 1, 2
""")


class MergeRefused(Exception):
    """The two ids can't be merged (the same account, or one is missing)."""


def is_guest(user: User) -> bool:
    return bool((user.preferences or {}).get("guest"))


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


async def _thread_words(from_id: uuid.UUID) -> list[BaseMessage]:
    """The words of `from`'s WhatsApp conversation (outside a turn: threads.py)."""
    from wi_super_root.agent.graph import get_agent_graph  # noqa: PLC0415 - the graph only when merging

    found = memory_context.exchanges(await memory_context.load_thread(get_agent_graph(), threads.thread_id_for(from_id)))
    words: list[BaseMessage] = []
    for e in found:
        message = thread_messages.user_message(e.text) if e.role == "user" else thread_messages.assistant_message(e.text)
        message.id = thread_messages.stamped_id(e.at)
        words.append(message)
    return words


async def _words_of(thread_id: str) -> list[BaseMessage]:
    """The words of one conversation (user's and Wi's, with their times)."""
    from wi_super_root.agent.graph import get_agent_graph  # noqa: PLC0415 - the graph only when merging

    words: list[BaseMessage] = []
    for e in memory_context.exchanges(await memory_context.load_thread(get_agent_graph(), thread_id)):
        message = thread_messages.user_message(e.text) if e.role == "user" else thread_messages.assistant_message(e.text)
        message.id = thread_messages.stamped_id(e.at)
        words.append(message)
    return words


async def _fold_guest_web_chats(from_id: uuid.UUID, into_id: uuid.UUID) -> int:
    """A guest's web chats, appended in order to the end of `into`'s latest
    web chat, which then opens first; the guest's chats are removed. Returns
    how many messages were added (0: `into` has no web chat - the guest's
    chats move over as they are, with the other rows)."""
    from wi_super_root.agent.graph import get_agent_graph  # noqa: PLC0415 - the graph only when merging

    async with db_manager.session() as session:
        target = (await session.execute(text(
            "SELECT id FROM problems WHERE user_id = :u AND channel = 'web' ORDER BY last_message_at DESC LIMIT 1"),
            {"u": into_id})).scalar()
        chats = (await session.execute(text(
            "SELECT id FROM problems WHERE user_id = :u AND channel = 'web' ORDER BY created_at"),
            {"u": from_id})).scalars().all()
    if target is None or not chats:
        return 0
    words: list[BaseMessage] = []
    for chat in chats:
        words += await _words_of(threads.web_thread(chat))
    if words:
        graph = get_agent_graph()
        await graph.aupdate_state({"configurable": {"thread_id": threads.web_thread(target)}}, {"messages": words})
    for chat in chats:
        await get_checkpointer().adelete_thread(threads.web_thread(chat))
        await chat_search.forget_thread(threads.web_thread(chat))
    async with db_manager.session() as session:
        await session.execute(text("DELETE FROM problems WHERE id = ANY(:ids)"), {"ids": list(chats)})
        await session.execute(text("UPDATE problems SET last_message_at = now() WHERE id = :t"), {"t": target})
        await session.commit()
    return len(words)


async def _move_rows(from_id: uuid.UUID, into_id: uuid.UUID) -> dict[str, int]:
    """Moves every row pointing at `from` to `into`; returns moved counts by table."""
    moved: dict[str, int] = {}
    async with db_manager.session() as session:
        keys = (await session.execute(_USER_FOREIGN_KEYS)).all()
        credit_tables = {"credit_wallets", "credit_transactions"}
        if any(table == "credit_wallets" for table, _ in keys):
            await credits.merge_credit(session, from_id, into_id)
        for table, column in keys:
            if table in credit_tables:
                continue
            if table == "users":
                # invited_by_id: people `from` invited now count as `into`'s (never `into` itself).
                await session.execute(
                    text(f"UPDATE users SET {_quoted(column)} = :into WHERE {_quoted(column)} = :from AND id <> :into"),  # noqa: S608  # nosec B608 - names from pg_catalog
                    {"into": into_id, "from": from_id})
                continue
            where = f"{_quoted(column)} = :from"
            try:
                async with session.begin_nested():
                    result = await session.execute(
                        text(f"UPDATE {_quoted(table)} SET {_quoted(column)} = :into WHERE {where}"),  # noqa: S608  # nosec B608 - names from pg_catalog
                        {"into": into_id, "from": from_id})
                count = result.rowcount or 0  # type: ignore[attr-defined]
            except IntegrityError:
                # Some rows collide with `into`'s own: move them one by one, leave the colliding ones.
                count = 0
                rows = (await session.execute(
                    text(f"SELECT ctid::text FROM {_quoted(table)} WHERE {where}"),  # noqa: S608  # nosec B608 - names from pg_catalog
                    {"from": from_id})).scalars().all()
                for ctid in rows:
                    try:
                        async with session.begin_nested():
                            await session.execute(
                                text(f"UPDATE {_quoted(table)} SET {_quoted(column)} = :into WHERE ctid = CAST(CAST(:ctid AS text) AS tid)"),  # noqa: S608  # nosec B608 - names from pg_catalog
                                {"into": into_id, "ctid": ctid})
                        count += 1
                    except IntegrityError:
                        pass
            if count:
                moved[table] = moved.get(table, 0) + count
        await session.commit()
    return moved


async def _copy_identity(from_id: uuid.UUID, into_id: uuid.UUID) -> None:
    async with db_manager.session() as session:
        source = await session.get(User, from_id)
        target = await session.get(User, into_id)
        if source is None or target is None:
            return
        email = source.email
        if email and not target.email:
            source.email = None             # unique: free it before `into` takes it
            await session.flush()
            target.email = email
        for field in _COPIED_FIELDS:
            if getattr(target, field) is None and getattr(source, field) is not None:
                setattr(target, field, getattr(source, field))
        preferences = dict(target.preferences or {})
        preferences.pop("guest", None)
        preferences.pop("guest_messages", None)
        target.preferences = preferences
        await session.commit()


async def merge(from_id: uuid.UUID, into_id: uuid.UUID) -> dict[str, Any]:
    """Folds account `from_id` into `into_id` (see the module docstring)."""
    if from_id == into_id:
        raise MergeRefused("the same account")
    async with db_manager.session() as session:
        source = await session.get(User, from_id)
        target = await session.get(User, into_id)
    if source is None or target is None:
        raise MergeRefused("no such account")

    # The WhatsApp conversation folds into the target's; web chats (keyed by
    # chat, threads.py) move with their problems rows in _move_rows.
    words = await _thread_words(from_id)
    if words:
        await append_to_thread(into_id, target.phone_number or "", words)
    folded = await _fold_guest_web_chats(from_id, into_id) if is_guest(source) else 0
    moved = await _move_rows(from_id, into_id)
    await _copy_identity(from_id, into_id)

    from wi_super_root.internal_api import delete_account_everywhere  # noqa: PLC0415 - avoids an import cycle

    async with db_manager.session() as session:
        source = await session.get(User, from_id)
    await delete_account_everywhere(source, None)
    logger.info("accounts merged", extra={"from_user_id": str(from_id), "into_user_id": str(into_id),
                                          "messages": len(words), "web_messages": folded, "moved": moved})
    return {"status": "merged", "messages": len(words), "web_messages": folded, "moved": moved}


async def sweep_guests(now: datetime | None = None) -> int:
    """Deletes guest accounts nobody has used for GUEST_IDLE_DAYS; returns how many."""
    from wi_super_root.internal_api import delete_account_everywhere  # noqa: PLC0415 - avoids an import cycle

    cutoff = (now or datetime.now(UTC)) - timedelta(days=GUEST_IDLE_DAYS)
    async with db_manager.session() as session:
        ids = (await session.execute(text(
            "SELECT id FROM users WHERE preferences ? 'guest' AND updated_at < :cutoff LIMIT 500"),
            {"cutoff": cutoff})).scalars().all()
    deleted = 0
    for user_id in ids:
        try:
            async with db_manager.session() as session:
                user = await session.get(User, user_id)
            if user is not None and is_guest(user):
                await delete_account_everywhere(user, None)
                deleted += 1
        except Exception:
            logger.warning("could not delete an idle guest", exc_info=True, extra={"user_id": str(user_id)})
    return deleted
