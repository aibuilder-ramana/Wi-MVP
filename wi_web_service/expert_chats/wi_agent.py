"""The chat with the Wi agent inside the app (`chat_id` "wi"): the same
conversation the user has with Wi on WhatsApp. The agent and its thread live
in wi-super-root; this module calls its internal endpoints with the service
token (like expert.py) and turns the answers into the chat's events.

    GET  /internal/agent/history/{user_id}   the conversation, as the app shows it
    POST /internal/agent/message             one message from the app

A message is answered in the background: POST /api/chats/wi/messages returns
the user's bubble at once (pending), and the agent's answer arrives over the
event stream - `typing` (who "wi") while it works, then `message` for the
user's bubble (done, or failed: agent_busy / failed) and each of Wi's. A turn
can take minutes (up to 60 s waiting for a WhatsApp turn of the same person,
then up to 180 s), so the call is not tied to the request. Nothing here sends
anything on WhatsApp, and wi-super-root's turn from the app doesn't either.

Behind EXPERT_CHAT_WI_AGENT_ENABLED (off: the Wi row keeps its fixed preview
and these routes answer 404 `wi_agent_disabled`). Never logged: message text,
phone numbers.
"""
import asyncio
import logging
import uuid
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import HTTPException

from wi_common.db.session import db_manager
from wi_common.security.service_auth import service_headers

from ..config import get_settings
from . import events, views
from .schemas import LastMessage, TypingEvent, WiMessage, WiMessageEvent, WiMessagesPage, WiSendIn, WiTurn

logger = logging.getLogger("wi_web_service.expert_chats")

# wi-super-root waits up to 60 s for the person's turn lock, then runs the
# turn for up to AGENT_TURN_TIMEOUT_SECONDS (180 s): past this, it is lost.
TURN_TIMEOUT_SECONDS = 250.0
HISTORY_TIMEOUT_SECONDS = 10.0
# The list's preview must not hold the list up for long; without it the row shows the fixed one.
PREVIEW_TIMEOUT_SECONDS = 3.0
# The front hides "typing" ~5 s after the last one.
TYPING_EVERY_SECONDS = 4.0
# A repeated POST with the same client_id (a retry, a double tap) is not sent again for this long.
SEND_ONCE_SECONDS = 600
MAX_TEXT_CHARS = 4000
PAGE_SIZE = 50
MAX_PAGE_SIZE = 200

# Tests swap in an httpx.MockTransport (the edge: wi-super-root).
_transport: list[httpx.AsyncBaseTransport] = []


def enabled() -> bool:
    return get_settings().app.expert_chat_wi_agent_enabled


def require_enabled() -> None:
    if not enabled():
        raise HTTPException(status_code=404, detail={"code": "wi_agent_disabled"})


def _client(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=get_settings().admin.super_root_url, timeout=timeout, headers=service_headers(),
        transport=_transport[0] if _transport else None,
    )


# ---------------------------------------------------------------- reading

async def _history(user_id: uuid.UUID, before: str | None, limit: int, timeout: float) -> WiMessagesPage:
    params: dict[str, str | int] = {"limit": limit}
    if before is not None:
        params["before"] = before
    async with _client(timeout) as client:
        response = await client.get(f"/internal/agent/history/{user_id}", params=params)
    response.raise_for_status()
    # Only the fields WiMessage declares come through (pydantic ignores the rest).
    return WiMessagesPage.model_validate(response.json())


async def history(user_id: uuid.UUID, before: str | None, limit: int) -> WiMessagesPage:
    """A page of the conversation; 502 `agent_unavailable` if wi-super-root can't answer."""
    try:
        return await _history(user_id, before, max(1, min(limit, MAX_PAGE_SIZE)), HISTORY_TIMEOUT_SECONDS)
    except (httpx.HTTPError, ValueError):
        logger.warning("wi agent history unavailable", exc_info=True, extra={"user_id": str(user_id)})
        raise HTTPException(status_code=502, detail={"code": "agent_unavailable"}) from None


def last_of(message: WiMessage) -> LastMessage:
    """The list's preview of a message. A message with a card previews as the
    card ("Connect Google"), not its text: that text holds a signed connect link."""
    preview = message.cards[0].title if message.cards else views.preview_of(message.text_md)
    return LastMessage(preview=preview, sender="user" if message.role == "user" else "wi", at=message.at, ticks=None)


async def last_message(user_id: uuid.UUID) -> LastMessage | None:
    """The Wi row's last message; None (the fixed preview) when the chat is
    off, empty, or wi-super-root does not answer in time - never an error."""
    if not enabled():
        return None
    try:
        found = await _history(user_id, None, 1, PREVIEW_TIMEOUT_SECONDS)
    except (httpx.HTTPError, ValueError):
        logger.warning("wi agent preview unavailable", exc_info=True, extra={"user_id": str(user_id)})
        return None
    return last_of(found.messages[-1]) if found.messages else None


# ---------------------------------------------------------------- sending

# Strong references to the running turns: asyncio only keeps weak ones.
_TASKS: set[asyncio.Task[None]] = set()


def _task_done(task: asyncio.Task[None]) -> None:
    _TASKS.discard(task)
    if not task.cancelled() and (error := task.exception()) is not None:
        logger.error("wi agent turn task failed", exc_info=error)


def spawn(job: Callable[[], Coroutine[Any, Any, None]]) -> None:
    """The one door to the background (tests replace it to run jobs by hand)."""
    task = asyncio.create_task(job())
    _TASKS.add(task)
    task.add_done_callback(_task_done)


def _validation(field: str) -> HTTPException:
    return HTTPException(status_code=422, detail={"code": "validation", "field": field})


def _checked(body: WiSendIn) -> WiSendIn:
    client_id = body.client_id.strip()
    if not 1 <= len(client_id) <= 64:
        raise _validation("client_id")
    text = (body.text or "").strip() or None
    if (text is None) == (body.button_id is None):
        raise _validation("text")
    if text is not None and len(text) > MAX_TEXT_CHARS:
        raise _validation("text")
    if body.button_id is not None and not 1 <= len(body.button_id) <= 128:
        raise _validation("button_id")
    title = (body.button_title or "").strip()[:40] or None
    return WiSendIn(client_id=client_id, text=text, button_id=body.button_id, button_title=title)


async def _first_send(user_id: uuid.UUID, client_id: str) -> bool:
    """False for a repeat of a message already sent. Redis down: sent anyway
    (an answer beats a lost message; wi-super-root's own writes key off the
    client_id too)."""
    try:
        return bool(await events._redis().set(f"wi-agent-send:{user_id}:{client_id}", "1",
                                              nx=True, ex=SEND_ONCE_SECONDS))
    except Exception:
        logger.warning("wi agent send dedupe unavailable", exc_info=True, extra={"user_id": str(user_id)})
        return True


async def send(user_id: uuid.UUID, body: WiSendIn) -> WiMessage:
    """The user's bubble, pending; the agent answers in the background."""
    body = _checked(body)
    pending = WiMessage(
        id=f"web:{body.client_id}", role="user", text_md=body.text or body.button_title or "",
        at=datetime.now(UTC), at_exact=True, source="typed" if body.text else "tap", status="pending",
        client_id=body.client_id,
    )
    if await _first_send(user_id, body.client_id):
        spawn(lambda: answer(user_id, body, pending))
    return pending


async def _typing(user_id: uuid.UUID, on: bool) -> None:
    await events.safely("typing", events.publish([user_id], "typing", TypingEvent(chat_id=views.WI_ID, who="wi", on=on)))


async def _keep_typing(user_id: uuid.UUID) -> None:
    """Repeated while the agent works: the front hides it a few seconds after the last one."""
    while True:
        await asyncio.sleep(TYPING_EVERY_SECONDS)
        await _typing(user_id, True)


async def _ask(user_id: uuid.UUID, body: WiSendIn) -> WiTurn | str:
    """wi-super-root's answer, or why there is none: agent_busy | failed."""
    payload = {"user_id": str(user_id), **body.model_dump(exclude_none=True)}
    try:
        async with _client(TURN_TIMEOUT_SECONDS) as client:
            response = await client.post("/internal/agent/message", json=payload)
    except httpx.HTTPError:
        logger.error("wi agent turn call failed", exc_info=True, extra={"user_id": str(user_id)})
        return "failed"
    if response.status_code == 409:
        return "agent_busy"
    if response.status_code != 200:
        logger.error("wi agent turn refused", extra={"user_id": str(user_id), "status": response.status_code})
        return "failed"
    try:
        return WiTurn.model_validate(response.json())
    except ValueError:
        logger.error("wi agent turn answer unreadable", exc_info=True, extra={"user_id": str(user_id)})
        return "failed"


async def _publish(user_id: uuid.UUID, messages: list[WiMessage]) -> None:
    await events.publish_frames({user_id: [
        events.frame("message", WiMessageEvent(chat_id="wi", message=message)) for message in messages]})


async def answer(user_id: uuid.UUID, body: WiSendIn, pending: WiMessage) -> None:
    """The turn, in the background: typing while wi-super-root works, then
    the messages and the Wi row's new last message, as events."""
    await _typing(user_id, True)
    typing = asyncio.create_task(_keep_typing(user_id))
    try:
        result = await _ask(user_id, body)
    finally:
        typing.cancel()
    await _typing(user_id, False)
    if isinstance(result, str):
        failed = pending.model_copy(update={"status": "failed", "error": result})
        await events.safely("message", _publish(user_id, [failed]))
        return
    user_message = result.user_message.model_copy(update={"client_id": body.client_id, "status": "done"})
    shown = [user_message, *result.messages]
    await events.safely("message", _publish(user_id, shown))
    await events.safely("chat", _row_changed(user_id, shown[-1]))


async def _row_changed(user_id: uuid.UUID, last: WiMessage) -> None:
    async with db_manager.session() as session:
        summary = await views.wi_summary(session, user_id, last_of(last))
    await events.chats_changed(user_id, [summary])
