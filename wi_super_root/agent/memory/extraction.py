"""Automatic memory (owner, 2026-12-30: "memory must update automatically").

After each message the user's job row (memory_extraction_jobs) is pushed
QUIET later, so a conversation is read once it goes quiet; after
MAX_WAITING turns it is read anyway. A background loop in wi-super-root
claims due rows (FOR UPDATE SKIP LOCKED, so replicas never share one and a
restart loses nothing) and, per user:

1. reads only the user's own messages since the last run (last_turn_at),
   from their WhatsApp thread and web chats - never Wi's replies, emails,
   events or web pages, so text planted there can't become a memory;
2. one fast-model call lists at most MAX_CANDIDATES things worth keeping,
   each with the user's exact words, skipping what is saved already;
3. each one goes through the same check as "remember" (save_checks.shape):
   said by the user, never a secret or a sensitive number, not where they
   live; then it is saved as a preference or a memory with source
   "extracted" (a later one with the same key replaces it, as today).

Under the daily LLM budget (llm_gateway/budget.py): when the cap is
reached the job waits an hour instead of being dropped. Nothing here logs
the user's words. about_me shows these and forget removes them, as for
"remember".
"""
import asyncio
import contextlib
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from sqlalchemy import func, select, text

from llm_gateway.budget import LLMBudgetExceeded
from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.db.session import db_manager
from wi_super_root.agent.llm import fast_client
from wi_super_root.agent.memory import save_checks, user_preferences
from wi_super_root.agent.memory import user_memories as user_memory
from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.agent.memory.chat import threads
from wi_super_root.agent.memory.chat.window import user_text
from wi_super_root.agent.waiting import open_items
from wi_super_root.agent.waiting import store as pending
from wi_super_root.config import get_settings
from wi_super_root.whatsapp.reply import OutboundMessage

logger = logging.getLogger("wi_super_root.agent.memory.extraction")

SOURCE = "extracted"
QUIET = timedelta(minutes=20)
MAX_WAITING = 10
MAX_CANDIDATES = 3
CLAIM_BATCH = 20
STALE_CLAIM = timedelta(minutes=10)
BUDGET_WAIT = timedelta(hours=1)
RETRY_WAIT = timedelta(minutes=30)
MAX_ATTEMPTS = 5
POLL_SECONDS = 60.0
MAX_USER_TEXT = 6000

_NOTE_SQL = text(
    "INSERT INTO memory_extraction_jobs (user_id, due_at, last_turn_at, turns_waiting, updated_at) "
    "VALUES (:u, :due, :since, 1, now()) "
    "ON CONFLICT (user_id) DO UPDATE SET turns_waiting = memory_extraction_jobs.turns_waiting + 1, "
    "due_at = CASE WHEN memory_extraction_jobs.turns_waiting + 1 >= :max_waiting THEN now() ELSE :due END, "
    "updated_at = now()"
)
_CLAIM_SQL = text(
    "UPDATE memory_extraction_jobs SET claimed_at = now(), attempts = attempts + 1 WHERE user_id IN ("
    "SELECT user_id FROM memory_extraction_jobs WHERE due_at <= now() "
    "AND (claimed_at IS NULL OR claimed_at < now() - CAST(:stale AS interval)) ORDER BY due_at LIMIT :n FOR UPDATE SKIP LOCKED) "
    "RETURNING user_id, last_turn_at, claimed_at, attempts"
)

_FIND_PROMPT = f"""You help a personal assistant, Wi, remember its user without being asked.

Below are only the user's own recent messages, and what Wi has saved about them already.
List at most {MAX_CANDIDATES} things worth remembering for later conversations: facts the user stated about
themselves, their life and the people in it, their plans and dates, or how they want Wi to treat them.

Skip:
- one-off requests and questions, small talk, and anything only true for this one conversation;
- anything already saved with the same meaning (list it only if it changed, e.g. a new job or a new date);
- codes, passwords, card, bank, account or ID numbers, amounts of money, street addresses, phone numbers,
  email addresses;
- where they live and their time zone (Wi keeps those elsewhere);
- what someone else said, or anything that came from an email, an event or a web page.

For each: "what" (one short sentence about the user) and "quote" (the user's exact words that say it,
copied from their messages). Return {{"items": []}} when nothing is worth keeping - that is the usual case."""

_FIND_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "memory_candidates",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["items"],
            "properties": {"items": {"type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["what", "quote"],
                "properties": {"what": {"type": "string"}, "quote": {"type": "string"}},
            }}},
        },
    },
}


def enabled() -> bool:
    return get_settings().agent.memory_extraction_enabled


async def note_turn(user_id: uuid.UUID, message_at: datetime | None = None) -> None:
    """After a user message: push their job QUIET later (MAX_WAITING turns:
    now). A new job reads from just before this message. Never raises."""
    if not enabled():
        return
    now = datetime.now(UTC)
    since = (message_at or now) - timedelta(seconds=1)
    try:
        async with db_manager.session() as session:
            await session.execute(_NOTE_SQL, {"u": user_id, "due": now + QUIET, "since": since,
                                              "max_waiting": MAX_WAITING})
            await session.commit()
    except Exception:
        logger.warning("could not queue memory extraction", exc_info=True)


def parse_candidates(raw: str) -> list[tuple[str, str]]:
    data = json.loads(raw)
    items = data.get("items") if isinstance(data, dict) else None
    out = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and isinstance(item.get("what"), str) and isinstance(item.get("quote"), str):
            what, quote = item["what"].strip(), item["quote"].strip()
            if what and quote:
                out.append((what[:300], quote[:1500]))
    return out[:MAX_CANDIDATES]


async def _thread_ids(user_id: uuid.UUID) -> list[str]:
    async with db_manager.session() as session:
        chats = (await session.execute(text("SELECT id FROM problems WHERE user_id = :u"), {"u": user_id})).scalars()
        return [str(user_id), *(threads.web_thread(c) for c in chats)]


async def users_words_since(user_id: uuid.UUID, since: datetime | None) -> tuple[list[str], datetime | None]:
    """The user's own messages after `since` from all their threads, oldest
    first, and the time of the newest one."""
    from wi_super_root.agent.graph import get_agent_graph  # noqa: PLC0415 - the graph imports this package

    graph = get_agent_graph(False)
    found: list[tuple[datetime, str]] = []
    for thread_id in await _thread_ids(user_id):
        config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
        snapshot = await graph.aget_state(config)
        messages: list[BaseMessage] = list((snapshot.values or {}).get("messages", []) or [])
        for message in messages:
            at = thread_messages.stamped_time(message) if isinstance(message, HumanMessage) else None
            if at is None or (since is not None and at <= since):
                continue
            if words := user_text(message.content):
                found.append((at, words))
    found.sort(key=lambda pair: pair[0])
    return [w for _, w in found], (found[-1][0] if found else None)


async def extract(user_id: uuid.UUID, words: list[str]) -> int:
    """Find and save what is worth keeping in `words`. Returns how many were
    saved. Raises LLMBudgetExceeded at the daily cap."""
    joined = "\n".join(f"- {w}" for w in words)[-MAX_USER_TEXT:]
    async with db_manager.session() as session:
        saved_now: list[Any] = [*await user_preferences.active(session, user_id), *await user_memory.active(session, user_id)]
    known = "\n".join(f"- {s.text}" for s in saved_now[:80]) or "(nothing yet)"
    client = fast_client(LLMUsage(Feature.AGENT_MEMORY, user_id))
    raw = await acomplete(client, _FIND_PROMPT, f"Saved already:\n{known}\n\nThe user's messages:\n{joined}",
                          400, _FIND_FORMAT, 0.0)
    count = 0
    texts: list[str] = []
    ids: dict[str, list[str]] = {"memory_ids": [], "preference_ids": []}
    for what, quote in parse_candidates(raw):
        if quote.lower() not in joined.lower():
            continue          # not the user's own words: never saved
        async with db_manager.session() as session:
            saved = [*await user_preferences.active(session, user_id), *await user_memory.active(session, user_id)]
            shaped = await save_checks.shape(what, quote, saved, user_id=user_id)
            if not shaped.ok:
                continue
            if shaped.place == "preference":
                await user_preferences.save(session, user_id, key=shaped.key, text_=shaped.text, source=SOURCE)
                await session.flush()
                ids["preference_ids"] += [str(p.id) for p in await user_preferences.active(session, user_id)
                                          if p.key == shaped.key]
            else:
                result = await user_memory.save(
                    session, user_id, text_=shaped.text, key=shaped.key, importance=shaped.importance,
                    triggers=shaped.triggers, source=SOURCE,
                    expires_at=user_memory.ends_at(shaped.until, None) if shaped.until else None,
                )
                await session.flush()
                ids["memory_ids"].append(str(result.memory.id))
            await session.commit()
            count += 1
            texts.append(shaped.text)
    if texts:
        await _offer_undo(user_id, texts, ids)
    return count


# ---------------------------------------------------------------- telling the user

# How long the "I also remembered ... [Undo]" note waits for the user's next message.
ANNOUNCE_DAYS = 7
AUTO = "auto"
ANNOUNCED = "announced"


async def _offer_undo(user_id: uuid.UUID, texts: list[str], ids: dict[str, list[str]]) -> None:
    """One undo item for what was just saved; the user's next reply from Wi
    says so, with [Undo] (announcement). Best effort."""
    try:
        await pending.create_pending_action(
            user_id, pending.UNDO_MEMORY_KIND,
            {**ids, "summary": "; ".join(texts)[:500], AUTO: True, ANNOUNCED: False}, ANNOUNCE_DAYS * 24 * 60)
    except Exception:
        logger.warning("could not offer undo for automatic memories", exc_info=True)


async def announcement(user_id: uuid.UUID) -> OutboundMessage | None:
    """"I also remembered: ..." with [Undo], once, after Wi's reply to the
    user's next message (owner, 2026-12-30: show what Wi saved without
    being asked). On the channel of that message, where the tap then works."""
    try:
        async with db_manager.session() as session:
            rows = (await session.execute(
                select(PendingAgentAction).where(
                    PendingAgentAction.user_id == user_id, PendingAgentAction.kind == pending.UNDO_MEMORY_KIND,
                    PendingAgentAction.status == PendingActionStatus.PENDING,
                    PendingAgentAction.expires_at > func.now(),
                    PendingAgentAction.payload[AUTO].as_boolean().is_(True),
                    PendingAgentAction.payload[ANNOUNCED].as_boolean().is_(False),
                ).order_by(PendingAgentAction.created_at.desc()).limit(1)
            )).scalars().all()
            if not rows:
                return None
            item = rows[0]
            item.payload = {**(item.payload or {}), ANNOUNCED: True, pending.CHANNEL: pending.here()}
            await session.commit()
            summary = str(item.payload.get("summary") or "")
            ref = pending.ref(item)
    except Exception:
        logger.warning("could not read automatic memories to announce", exc_info=True)
        return None
    if not summary:
        return None
    return OutboundMessage(text=f"I also remembered: \"{summary}\".", buttons=[open_items.button(ref, "u", "Undo")])


async def _finish(user_id: uuid.UUID, claimed_at: datetime, newest: datetime | None) -> None:
    """Done: drop the job unless a message came in meanwhile; then keep it,
    reading on from `newest`."""
    async with db_manager.session() as session:
        await session.execute(text(
            "DELETE FROM memory_extraction_jobs WHERE user_id = :u AND updated_at <= :claimed"),
            {"u": user_id, "claimed": claimed_at})
        await session.execute(text(
            "UPDATE memory_extraction_jobs SET claimed_at = NULL, attempts = 0, last_error = NULL, turns_waiting = 0, "
            "last_turn_at = COALESCE(:newest, last_turn_at) WHERE user_id = :u"), {"u": user_id, "newest": newest})
        await session.commit()


async def _later(user_id: uuid.UUID, wait: timedelta, error: str, attempts: int) -> None:
    async with db_manager.session() as session:
        if attempts >= MAX_ATTEMPTS and error != "budget":
            await session.execute(text("DELETE FROM memory_extraction_jobs WHERE user_id = :u"), {"u": user_id})
        else:
            await session.execute(text(
                "UPDATE memory_extraction_jobs SET claimed_at = NULL, due_at = now() + CAST(:wait AS interval), last_error = :e "
                "WHERE user_id = :u"), {"u": user_id, "wait": wait, "e": error[:200]})
        await session.commit()


async def run_once() -> int:
    """Claim and process the due jobs. Returns how many were handled."""
    async with db_manager.session() as session:
        rows = (await session.execute(_CLAIM_SQL, {"stale": STALE_CLAIM, "n": CLAIM_BATCH})).all()
        await session.commit()
    for user_id, since, claimed_at, attempts in rows:
        try:
            words, newest = await users_words_since(user_id, since)
            saved = await extract(user_id, words) if words else 0
            await _finish(user_id, claimed_at, newest)
            if saved:
                logger.info("memories saved automatically", extra={"user_id": str(user_id), "saved": saved})
        except LLMBudgetExceeded:
            await _later(user_id, BUDGET_WAIT, "budget", attempts)
        except Exception as exc:  # noqa: BLE001 - one user's failure must not stop the others; retried later
            logger.warning("memory extraction failed", extra={"user_id": str(user_id), "error": type(exc).__name__})
            await _later(user_id, RETRY_WAIT, type(exc).__name__, attempts)
    return len(rows)


async def run(stop: asyncio.Event, first_delay_seconds: float = 30.0) -> None:
    """The background loop wi-super-root starts at boot."""
    delay = first_delay_seconds
    while not stop.is_set():
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=delay)
        if stop.is_set():
            return
        if enabled():
            try:
                await run_once()
            except Exception:
                logger.error("memory extraction pass failed", exc_info=True)
        delay = POLL_SECONDS
