"""Real-time events of the chats: one Server-Sent Events stream per browser tab,
GET /api/chats/events, fed by Redis pub/sub so it works across replicas.

- Every user has one channel, `chat-events:{user_id}`. An event is published
  to each side of the chat that should see it, already rendered as an SSE
  frame for that side (a Message's `mine` and `ticks`, a ChatSummary's
  `role` and `unread` depend on who looks), with the same JSON as the REST API.
- "Online" is only "someone is subscribed to my channel" (PUBSUB NUMSUB),
  never a key of its own. It is used for the delivered tick alone.
- At most MAX_STREAMS streams per user. Each open stream holds a slot in a
  sorted set whose score is when it expires; the stream refreshes it every
  heartbeat and removes it when it ends, and a slot left behind by a crashed
  replica expires by itself after SLOT_TTL_SECONDS.

Everything here is best effort after the data was committed: a failure to
publish is logged (ids only, never text) and never fails the request. The
front never relies on the stream alone (it refetches on reconnect).
"""
import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from typing import Any

import anyio
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from wi_common.db.models import Expert, ExpertChat, ExpertChatMessage
from wi_common.db.session import db_manager
from wi_common.security.redis import get_redis

from . import actions, views
from .access import Viewer, load_viewer_by_id
from .schemas import (
    ChatEvent,
    ChatSummary,
    ConsultationChangedEvent,
    MessageEvent,
    Role,
    TicksEvent,
    TypingEvent,
)

logger = logging.getLogger("wi_expert.expert_chats")

HEARTBEAT_SECONDS = 15.0
RETRY_MS = 3000
MAX_STREAMS = 5
SLOT_TTL_SECONDS = 45  # three heartbeats
# A stream ends after this and the browser reconnects (retry), so a revoked
# or expired session does not keep receiving events for long.
STREAM_MAX_SECONDS = 30 * 60
TYPING_THROTTLE_SECONDS = 3
CLEANUP_SECONDS = 5.0

# Tests swap in an in-memory Redis (like auth.store.use); None: the shared client.
_redis_override: list[Any] = []


def use_redis(client: Any) -> Any:
    """Use `client` instead of the shared Redis (None: back to the shared one).
    Returns the previous override. For tests."""
    previous = _redis_override[0] if _redis_override else None
    _redis_override.clear()
    if client is not None:
        _redis_override.append(client)
    return previous


def _redis() -> Redis:
    return _redis_override[0] if _redis_override else get_redis()


def channel(user_id: uuid.UUID) -> str:
    return f"chat-events:{user_id}"


def frame(event: str, data: BaseModel) -> str:
    """One SSE frame. Pydantic's compact JSON has no newline, so one data line."""
    return f"event: {event}\ndata: {data.model_dump_json()}\n\n"


# ---------------------------------------------------------------- Redis primitives

async def publish(user_ids: Iterable[uuid.UUID], event: str, data: BaseModel) -> None:
    """The same event to several users (ticks, typing: nothing in them depends on who looks)."""
    text = frame(event, data)
    await publish_frames({user_id: [text] for user_id in user_ids})


async def publish_frames(frames: dict[uuid.UUID, list[str]]) -> None:
    redis = _redis()
    for user_id, texts in frames.items():
        for text in texts:
            await redis.publish(channel(user_id), text)


async def is_online(user_id: uuid.UUID) -> bool:
    """Someone (any tab, any replica) is subscribed to this user's channel."""
    [(_, count)] = await _redis().pubsub_numsub(channel(user_id))
    return int(count) > 0


def _slots_key(user_id: uuid.UUID) -> str:
    return f"chat-streams:{user_id}"


async def open_slot(user_id: uuid.UUID) -> str | None:
    """Take one of the user's MAX_STREAMS stream slots; None when all are taken."""
    key, slot, now = _slots_key(user_id), uuid.uuid4().hex, time.time()
    async with _redis().pipeline(transaction=True) as pipe:
        pipe.zremrangebyscore(key, "-inf", now)
        pipe.zadd(key, {slot: now + SLOT_TTL_SECONDS})
        pipe.zcard(key)
        pipe.expire(key, SLOT_TTL_SECONDS)
        _, _, count, _ = await pipe.execute()
    if int(count) > MAX_STREAMS:
        await _redis().zrem(key, slot)
        return None
    return slot


async def _refresh_slot(user_id: uuid.UUID, slot: str) -> None:
    key = _slots_key(user_id)
    async with _redis().pipeline(transaction=True) as pipe:
        pipe.zadd(key, {slot: time.time() + SLOT_TTL_SECONDS})
        pipe.expire(key, SLOT_TTL_SECONDS)
        await pipe.execute()


async def close_slot(user_id: uuid.UUID, slot: str) -> None:
    await _redis().zrem(_slots_key(user_id), slot)


async def typing_allowed(chat_id: uuid.UUID, user_id: uuid.UUID, on: bool) -> bool:
    """`on`: at most one every TYPING_THROTTLE_SECONDS per user and chat (the
    rest is ignored). `off` always goes through and resets the window."""
    key = f"chat-typing:{chat_id}:{user_id}"
    if not on:
        await _redis().delete(key)
        return True
    return bool(await _redis().set(key, "1", nx=True, ex=TYPING_THROTTLE_SECONDS))


async def typing(chat_id: uuid.UUID, user_id: uuid.UUID, to_user_id: uuid.UUID, event: TypingEvent) -> None:
    """`typing` to the other side, throttled per user and chat."""
    if await typing_allowed(chat_id, user_id, event.on):
        await publish([to_user_id], "typing", event)


# ---------------------------------------------------------------- the stream

async def stream(
    user_id: uuid.UUID, slot: str, on_connected: Callable[[], Awaitable[None]],
) -> AsyncIterator[str]:
    """The SSE body for one tab: `retry`, then every frame published to the
    user's channel, a `: ping` comment after HEARTBEAT_SECONDS of silence.
    `on_connected` runs once subscribed (so the user already counts as
    online). Always unsubscribes and frees the slot, also when cancelled
    (the client went away) or closed (aclose)."""
    pubsub = _redis().pubsub()
    clock = asyncio.get_running_loop().time
    try:
        await pubsub.subscribe(channel(user_id))
        yield f"retry: {RETRY_MS}\n\n"
        try:
            await on_connected()
        except Exception:
            logger.exception("chat events: on_connected failed", extra={"user_id": str(user_id)})
        started = last_sent = last_refresh = clock()
        while clock() - started < STREAM_MAX_SECONDS:
            now = clock()
            if now - last_refresh >= HEARTBEAT_SECONDS:
                await _refresh_slot(user_id, slot)
                last_refresh = now
            wait = HEARTBEAT_SECONDS - (now - last_sent)
            if wait <= 0:
                yield ": ping\n\n"
                last_sent = clock()
                continue
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=wait)
            if message is not None and message.get("type") == "message":
                yield message["data"]
                last_sent = clock()
    finally:
        # Shielded: when the client goes away the task is being cancelled,
        # and these awaits must still run (bounded, so a dead Redis can't hang it).
        # Typed alias: redis-py 8.1 (the CI pin) leaves `aclose` unannotated, 8.2 annotates it.
        aclose: Callable[[], Awaitable[None]] = pubsub.aclose
        with anyio.CancelScope(shield=True), anyio.move_on_after(CLEANUP_SECONDS):
            for step in (lambda: pubsub.unsubscribe(), aclose, lambda: close_slot(user_id, slot)):
                try:
                    await step()
                except Exception:
                    logger.warning("chat events: cleanup step failed", exc_info=True, extra={"user_id": str(user_id)})


class EventStreamResponse(StreamingResponse):
    """text/event-stream, never cached or transformed, never buffered by a
    proxy (X-Accel-Buffering). Closes its generator whatever ends the
    response (disconnect, error), so stream()'s cleanup always runs."""
    media_type = "text/event-stream"

    def __init__(self, content: AsyncIterator[str]) -> None:
        super().__init__(content, headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})
        self._events = content

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            closer = getattr(self._events, "aclose", None)
            if closer is not None:
                with anyio.CancelScope(shield=True):
                    await closer()


# ---------------------------------------------------------------- what the chat API publishes

async def _sides(session: AsyncSession, chat_id: uuid.UUID) -> tuple[ExpertChat, dict[Role, Viewer]] | None:
    """The chat (fresh) and its two members as viewers: the consulting user
    (who may be an expert too) and the user behind the expert."""
    own = aliased(Expert)
    row = (await session.execute(
        select(ExpertChat, Expert.id, Expert.user_id, Expert.lifecycle, own.id, own.lifecycle)
        .join(Expert, Expert.id == ExpertChat.expert_id)
        .outerjoin(own, own.user_id == ExpertChat.user_id)
        .where(ExpertChat.id == chat_id)
        .execution_options(populate_existing=True)
    )).first()
    if row is None:
        return None
    chat, expert_id, expert_user_id, expert_lifecycle, own_id, own_lifecycle = row
    return chat, {
        "user": Viewer(chat.user_id, own_id, own_lifecycle),
        "expert": Viewer(expert_user_id, expert_id, expert_lifecycle),
    }


def ticks_of(chat: ExpertChat) -> TicksEvent:
    return TicksEvent(
        chat_id=str(chat.id), user_delivered_at=chat.user_delivered_at, user_read_at=chat.user_read_at,
        expert_delivered_at=chat.expert_delivered_at, expert_read_at=chat.expert_read_at,
        twin_read_at=chat.twin_read_at,
    )


async def _summary(session: AsyncSession, viewer: Viewer, chat_id: uuid.UUID) -> ChatSummary:
    [summary] = await views.load_summaries(session, viewer, chat_ids=[chat_id], include_wi=False)
    return summary


def _receiver(message: ExpertChatMessage) -> Role | None:
    """Whose delivered mark a message can move: the other side of a finished text."""
    if message.kind == "system" or message.status != "done":
        return None
    return "expert" if message.sender == "user" else "user"


async def message_saved(chat_id: uuid.UUID, message: ExpertChatMessage) -> None:
    """After a message was committed: `message` and `chat` to both sides; if
    the receiver is online, their delivered mark moves now and both get `ticks`."""
    async with db_manager.session() as session:
        found = await _sides(session, chat_id)
        if found is None:
            return
        chat, sides = found
        receiver = _receiver(message)
        moved = bool(receiver and await is_online(sides[receiver].user_id)
                     and await actions.mark_delivered(session, sides[receiver], [chat_id]))
        frames: dict[uuid.UUID, list[str]] = {}
        for role, viewer in sides.items():
            # load_summaries re-reads the chat (populate_existing): its marks are current below.
            summary = await _summary(session, viewer, chat_id)
            texts: list[str] = []
            # The twin's switch lines are for the expert only (D23); the user
            # still gets the row, which carries the twin's new state.
            if not (role == "user" and views.hidden_from_user(message)):
                texts.append(frame("message", MessageEvent(
                    chat_id=str(chat_id), message=views.message_out(chat, message, role))))
            texts.append(frame("chat", ChatEvent(chat=summary)))
            frames[viewer.user_id] = texts
        ticks = ticks_of(chat) if moved else None
    if ticks is not None:
        for texts in frames.values():
            texts.append(frame("ticks", ticks))
    await publish_frames(frames)


async def ticks_changed(chat_ids: Iterable[uuid.UUID]) -> None:
    """The marks of these chats moved (delivered, read): `ticks` to both sides."""
    ids = list(dict.fromkeys(chat_ids))
    if not ids:
        return
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(ExpertChat, Expert.user_id).join(Expert, Expert.id == ExpertChat.expert_id)
            .where(ExpertChat.id.in_(ids)).execution_options(populate_existing=True)
        )).all()
    for chat, expert_user_id in rows:
        await publish([chat.user_id, expert_user_id], "ticks", ticks_of(chat))


async def chats_changed(user_id: uuid.UUID, summaries: Iterable[ChatSummary]) -> None:
    """Rows of one user's list changed (pin, twin switch, read): `chat` to that user's tabs."""
    await publish_frames({user_id: [frame("chat", ChatEvent(chat=summary)) for summary in summaries]})


async def consultation_changed(user_id: uuid.UUID, consultation_id: str, chat_id: str | None,
                               status: str, *, also_user_id: uuid.UUID | None = None) -> None:
    """A consultation was booked, seen or canceled: the expert's Calendar and
    "Needs you" refetch; the user's chat JoinCard follows the same event.
    `status` is "booked" or "canceled" (validated by the schema). `seen` stays
    expert-only; booking and canceling also reach the consultation's user."""
    recipients = [user_id] if also_user_id is None or also_user_id == user_id else [user_id, also_user_id]
    await publish(recipients, "consultation_changed", ConsultationChangedEvent(
        consultation_id=consultation_id, chat_id=chat_id, status=status,  # type: ignore[arg-type]
    ))


async def deliver_on_connect(user_id: uuid.UUID) -> None:
    """A tab connected: everything in my chats has reached me. Moves my
    delivered marks and tells both sides of each chat that moved."""
    async with db_manager.session() as session:
        viewer = await load_viewer_by_id(session, user_id)
        moved = await actions.mark_delivered(session, viewer)
    await ticks_changed(moved)


async def safely(what: str, step: Awaitable[None], **ids: str) -> None:
    """Run a publishing step after a commit; a failure is logged, never raised."""
    try:
        await step
    except Exception:
        logger.exception("chat events: %s failed", what, extra=ids)

