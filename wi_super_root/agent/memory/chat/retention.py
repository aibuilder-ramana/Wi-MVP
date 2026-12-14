"""Chat retention: Wi keeps a conversation for AGENT_CHAT_RETENTION_DAYS (30).

A background sweep in wi-super-root, every AGENT_CHAT_RETENTION_SWEEP_SECONDS
(6 h), one instance at a time (Postgres advisory lock):

- Each account's agent thread: turns older than the window are replaced by
  one short summary (messages.py), and the older checkpoints, which still
  held them and every tool result, are deleted. Only threads idle for an
  hour are touched, so a conversation in progress is never rewritten.
- Sign-up threads (keyed by phone, not by account) idle past the window
  are deleted outright.
- Drafts waiting for a YES (pending_agent_actions) are deleted a day after
  they expire.
- Short-term memories (user_memories.expires_at, "In Delhi until Fri 12
  Dec") are deleted once their day is over, with any older versions of
  them.
- Expert links (expert_recommendations) lose the context the Claude/ChatGPT
  connector kept with them (expert_profile.context: the chat summary and
  what the assistant knew about the user) once the link expires.
- query_events keeps its counts and timings, but the message preview and
  error text are blanked once older than the window.

Nothing here sends a message; a failure is logged and the next sweep tries again.
"""
import asyncio
import contextlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, RemoveMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from sqlalchemy import text

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_common.db.session import db_manager
from wi_super_root import telemetry
from wi_super_root.agent.llm import fast_client
from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.agent.memory.chat import threads
from wi_super_root.agent.memory.chat.checkpoints import get_checkpointer
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.memory.chat.retention")

# Any fixed number shared by every super-root replica.
_LOCK_KEY = 7_291_830_114
_IDLE = timedelta(hours=1)

_SUMMARY_PROMPT = (
    "You keep a short memory of a user's past conversations with Wi, a personal assistant on WhatsApp. "
    "Update the memory using the older conversation below, then reply with the updated memory only.\n"
    "Keep only what will help Wi later: preferences the user stated, facts they shared about themselves, "
    "and things still in progress or promised.\n"
    "Never include email or message contents, phone numbers, email addresses, street addresses, amounts, "
    "passwords or codes, or details about other people beyond a first name and their role.\n"
    "At most 8 short bullet points. If nothing is worth keeping, reply with NONE."
)


async def summarize(previous: str, older: list[BaseMessage], user_id: uuid.UUID) -> str:
    """The updated summary, or `previous` unchanged if the model call fails
    or finds nothing worth keeping. Never raises: retention must not depend
    on the summary being written."""
    transcript = thread_messages.transcript(older)
    if not transcript:
        return previous
    prompt = f"Current memory:\n{previous or '(empty)'}\n\nOlder conversation:\n{transcript}"
    try:
        client = fast_client(LLMUsage(Feature.AGENT_MEMORY, user_id))
        result = (await acomplete(client, _SUMMARY_PROMPT, prompt, 400, None, 0.0)).strip()
    except Exception:
        logger.warning("chat summary failed; keeping the previous summary", exc_info=True)
        return previous
    return previous if not result or result.upper() == "NONE" else result


async def _message_times(config: RunnableConfig, messages: list[BaseMessage]) -> dict[str, datetime]:
    """When each message was added: from its stamped id, else the first
    checkpoint of the thread that contains it."""
    times = {m.id: t for m in messages if m.id and (t := thread_messages.stamped_time(m))}
    if all(m.id in times or thread_messages.is_summary(m) for m in messages):
        return times
    # alist() yields newest first, so each older checkpoint overwrites: what
    # is left is the first checkpoint a message appeared in.
    async for item in get_checkpointer().alist(config):
        at = datetime.fromisoformat(item.checkpoint["ts"])
        for message in item.checkpoint.get("channel_values", {}).get("messages", []) or []:
            if message.id and not thread_messages.stamped_time(message):
                times[message.id] = at
    return times


def _turn_times(messages: list[BaseMessage], times: dict[str, datetime]) -> dict[str, datetime]:
    """A turn is as old as the user message that started it: Wi's replies and
    tool calls without a stamp of their own take that message's time. Stamped
    messages (a reminder Wi sent on its own) keep their own."""
    turn_started: datetime | None = None
    result = dict(times)
    for message in messages:
        if not message.id:
            continue
        if isinstance(message, HumanMessage):
            turn_started = times.get(message.id)
        elif turn_started is not None and not thread_messages.stamped_time(message):
            result[message.id] = turn_started
    return result


async def compact_thread(user_id: uuid.UUID, now: datetime, thread_id: str | None = None) -> str:
    """Applies the window to one account's thread. Returns what happened:
    "compacted", "kept" (nothing older than the window), "deleted"
    (everything was older and there was no summary to keep) or "empty"."""
    from wi_super_root.agent.graph import get_agent_graph  # graph imports this module's package

    days = get_settings().agent.chat_retention_days
    cutoff = now - timedelta(days=days)
    graph = get_agent_graph(False)       # both graphs share one state schema and checkpointer
    thread_id = thread_id or str(user_id)       # the WhatsApp thread unless told (threads.py)
    config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
    snapshot = await graph.aget_state(config)
    messages: list[BaseMessage] = list((snapshot.values or {}).get("messages", []))
    if not messages:
        return "empty"
    times = _turn_times(messages, await _message_times(config, messages))
    keep_from = thread_messages.first_kept_index(messages, times, cutoff)
    older = [m for m in messages[:keep_from] if not thread_messages.is_summary(m)]
    if not older:
        return "kept"

    summary = await summarize(thread_messages.previous_summary(messages), older, user_id)
    kept = [
        m if thread_messages.stamped_time(m) else m.model_copy(update={"id": thread_messages.stamped_id(times.get(m.id or "", now))})
        for m in messages[keep_from:]
    ]
    new_messages: list[BaseMessage] = ([thread_messages.summary_message(summary, days)] if summary else []) + kept
    if not new_messages:
        # Everything is past the window and there is no summary to keep:
        # nothing remains, so the whole thread goes. (Writing an empty
        # message list crashed LangGraph's routing - "list index out of
        # range" - on 2026-11-28.)
        await get_checkpointer().adelete_thread(thread_id)
        logger.info("chat thread deleted: nothing left within the window", extra={"user_id": str(user_id), "dropped": len(older)})
        return "deleted"
    await graph.aupdate_state(
        config, {"messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *new_messages]}, as_node="agent",
    )
    # The earlier checkpoints still hold every dropped message and tool result.
    await get_checkpointer().aprune([thread_id], strategy="keep_latest")
    logger.info("chat thread compacted", extra={"user_id": str(user_id), "dropped": len(older), "kept": len(kept)})
    return "compacted"


def _is_account_thread(thread_id: str) -> bool:
    """An account's WhatsApp thread or one of its web chats (threads.py)."""
    return threads.whatsapp_account_of(thread_id) is not None or threads.web_chat_of(thread_id) is not None


async def _web_chat_owner(chat_id: uuid.UUID) -> uuid.UUID | None:
    async with db_manager.session() as session:
        owner: uuid.UUID | None = (await session.execute(
            text("SELECT user_id FROM problems WHERE id = :id"), {"id": chat_id})).scalar_one_or_none()
    return owner


async def _threads() -> list[tuple[str, datetime]]:
    async with db_manager.session() as session:
        rows = (await session.execute(text(
            "SELECT thread_id, max(checkpoint->>'ts') FROM checkpoints WHERE checkpoint_ns = '' GROUP BY thread_id"
        ))).all()
    return [(thread_id, datetime.fromisoformat(last)) for thread_id, last in rows if last]


async def _sweep_threads(now: datetime) -> dict[str, int]:
    cutoff = now - timedelta(days=get_settings().agent.chat_retention_days)
    outcomes: dict[str, int] = {}
    for thread_id, last_active in await _threads():
        try:
            if not _is_account_thread(thread_id):
                if last_active >= cutoff:
                    continue
                await get_checkpointer().adelete_thread(thread_id)
                outcome = "deleted"
            elif last_active > now - _IDLE:
                outcome = "active"
            else:
                account = threads.whatsapp_account_of(thread_id)
                chat = threads.web_chat_of(thread_id)
                if account is not None:
                    outcome = await compact_thread(account, now)                       # WhatsApp
                elif chat is not None and (owner := await _web_chat_owner(chat)) is not None:
                    outcome = await compact_thread(owner, now, thread_id)              # a web chat
                else:
                    await get_checkpointer().adelete_thread(thread_id)                 # a web chat that is gone
                    outcome = "deleted"
        except Exception:
            # Not "thread": LogRecord reserves it, and logging raised inside
            # this handler, which stopped the whole sweep (2026-11-28).
            logger.error("chat retention failed for a thread", exc_info=True, extra={"thread_prefix": thread_id[:8]})
            outcome = "failed"
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
        telemetry.chat_retention.add(1, {"outcome": outcome})
    return outcomes


async def _sweep_tables(now: datetime) -> tuple[int, int, int, int]:
    cutoff = now - timedelta(days=get_settings().agent.chat_retention_days)
    async with db_manager.session() as session:
        # Waiting items that timed out are kept, inactive, so a button on an
        # old message can still answer them (open_items.find_for_tap); an
        # email queued for sending is left to undo_send's sweep. Deleted with
        # the chat they were shown in, after chat_retention_days.
        await session.execute(text(
            "UPDATE pending_agent_actions SET status = 'EXPIRED', payload = payload || '{\"timed_out\": true}'::jsonb "
            "WHERE status = 'PENDING' AND expires_at < :now AND payload->>'send_at' IS NULL"
        ), {"now": now})
        drafts = len((await session.execute(
            text("DELETE FROM pending_agent_actions WHERE expires_at < :before RETURNING 1"), {"before": cutoff},
        )).all())
        previews = len((await session.execute(text(
            "UPDATE query_events SET question_preview = '', error_message = NULL "
            "WHERE created_at < :before AND (question_preview <> '' OR error_message IS NOT NULL) RETURNING 1"
        ), {"before": cutoff})).all())
        memories = len((await session.execute(
            text("DELETE FROM user_memories WHERE expires_at < :now RETURNING 1"), {"now": now},
        )).all())
        contexts = len((await session.execute(text(
            "UPDATE expert_recommendations SET expert_profile = expert_profile - 'context' "
            "WHERE expires_at < :now AND expert_profile -> 'context' IS NOT NULL RETURNING 1"
        ), {"now": now})).all())
    return drafts, previews, memories, contexts


async def _sweep_guests(now: datetime) -> int:
    from wi_super_root import accounts  # noqa: PLC0415 - accounts imports the agent graph

    try:
        return await accounts.sweep_guests(now)
    except Exception:
        logger.warning("guest sweep failed", exc_info=True)
        return 0


async def sweep(now: datetime | None = None) -> dict[str, int] | None:
    """One pass. None if another replica holds the lock."""
    now = now or datetime.now(UTC)
    async with db_manager.session() as lock_session:
        if not (await lock_session.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": _LOCK_KEY})).scalar():
            return None
        try:
            result = await _sweep_threads(now)
            (result["drafts_deleted"], result["previews_cleared"], result["memories_expired"],
             result["expert_contexts_cleared"]) = await _sweep_tables(now)
            result["guests_deleted"] = await _sweep_guests(now)
        finally:
            await lock_session.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _LOCK_KEY})
    logger.info("chat retention sweep done", extra=result)
    return result


async def run(stop: asyncio.Event, first_delay_seconds: float = 60.0) -> None:
    """The background loop wi-super-root starts at boot."""
    delay = first_delay_seconds
    while not stop.is_set():
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=delay)
        if stop.is_set():
            return
        try:
            await sweep()
        except Exception:
            logger.error("chat retention sweep failed", exc_info=True)
        delay = get_settings().agent.chat_retention_sweep_seconds
