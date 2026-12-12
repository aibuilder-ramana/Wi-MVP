"""The user's conversation with Wi, read at handoff (D35).

Before the twin's first reply in a chat, it reads what the user told Wi, so
the user doesn't have to repeat themselves. The conversation belongs to the
user app (wi-super-root); we only read it, through

    GET {ADMIN_SUPER_ROOT_URL}/internal/web/messages/{user_id}   (service token)
    200 {"messages": [{"role": "user" | "wi", "text": str, "at": ISO | null}, ...]}
        the latest messages, oldest first, words only
    409 the user has no WhatsApp number, so no conversation with Wi

That shape is a contract with wi-super-root; tests/test_expert_wi_history.py
pins it. Extra fields are ignored, and so are unknown roles and messages
without usable text.

What the twin gets: only the messages from before the chat was opened (`at`
before chat.created_at; a message without `at` counts as older), the last
MAX_MESSAGES of them, each cut to MAX_MESSAGE_CHARS, and at most MAX_TOTAL_CHARS
in all (the newest are kept). Nothing is stored: the conversation is read
when needed and lives only in the prompt.

Never in the way: a 409, an error or a call slower than TIMEOUT_SECONDS mean
no history, and the twin answers as it would without it. The logs carry the
chat id, how many messages were used and the outcome ("ok", "no_whatsapp",
"unavailable"); never message text.
"""
import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from wi_common.security.service_auth import service_headers
from wi_expert.config import get_settings

logger = logging.getLogger("wi_expert.expert_chats.wi_history")

TIMEOUT_SECONDS = 3.0
MAX_MESSAGES = 20
MAX_MESSAGE_CHARS = 1_000
MAX_TOTAL_CHARS = 6_000
ROLES = ("user", "wi")

OK = "ok"
NO_WHATSAPP = "no_whatsapp"
UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class WiMessage:
    role: str                # "user" | "wi"
    text: str
    at: datetime | None      # None: an old message without a time


class _Unreadable(ValueError):
    pass


def _time(value: object) -> datetime | None:
    """The message's time (None: it has none). An unreadable one raises."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Unreadable
    try:
        at = datetime.fromisoformat(value)
    except ValueError as error:
        raise _Unreadable from error
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


def parse(payload: object) -> list[WiMessage]:
    """The messages in super-root's answer, oldest first. Tolerant: what it
    can't use (an unknown role, no text, an unreadable time) is skipped."""
    raw = payload.get("messages") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        raise ValueError("no messages list")
    found: list[WiMessage] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        role, text = item.get("role"), item.get("text")
        if role not in ROLES or not isinstance(text, str) or not text.strip():
            continue
        try:
            at = _time(item.get("at"))
        except _Unreadable:
            continue      # can't tell whether it came before the chat
        found.append(WiMessage(str(role), text.strip(), at))
    return found


def before_chat(messages: list[WiMessage], opened_at: datetime) -> list[WiMessage]:
    """What the twin reads: the messages from before the chat, within the limits."""
    older = [m for m in messages if m.at is None or m.at < opened_at][-MAX_MESSAGES:]
    kept: list[WiMessage] = []
    total = 0
    for message in reversed(older):
        text = message.text[:MAX_MESSAGE_CHARS]
        if total + len(text) > MAX_TOTAL_CHARS:
            break
        kept.append(WiMessage(message.role, text, message.at))
        total += len(text)
    return list(reversed(kept))


async def _fetch(user_id: uuid.UUID) -> tuple[str, list[WiMessage]]:
    url = f"{get_settings().admin.super_root_url.rstrip('/')}/internal/web/messages/{user_id}"
    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, headers=service_headers()) as client:
        response = await client.get(url)
    if response.status_code == 409:
        return NO_WHATSAPP, []
    response.raise_for_status()
    return OK, parse(response.json())


async def load(chat_id: uuid.UUID, user_id: uuid.UUID, opened_at: datetime) -> list[WiMessage]:
    """The user's conversation with Wi from before this chat; [] when there is
    none or it can't be read within TIMEOUT_SECONDS."""
    try:
        outcome, messages = await asyncio.wait_for(_fetch(user_id), TIMEOUT_SECONDS)
    except Exception as error:  # noqa: BLE001 - any failure means no history; the twin answers anyway
        # The type only: an error can quote the response.
        logger.warning("expert chat wi history", extra={
            "chat_id": str(chat_id), "outcome": UNAVAILABLE, "messages": 0, "error": type(error).__name__})
        return []
    used = before_chat(messages, opened_at)
    logger.info("expert chat wi history", extra={"chat_id": str(chat_id), "outcome": outcome, "messages": len(used)})
    return used

