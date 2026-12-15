"""Opening a chat between a user and an expert. Until the engine exists, our
team picks the expert by hand through POST /internal/expert-chats/open; the same
function will serve the engine later.

Short links: create_chat_link and resolve_chat_link.

Callers own the session and the transaction. Never log message text, phones,
link tokens or anything built from them (the URL, the hash).
"""
import hashlib
import hmac
import logging
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import ChatLink, Expert, ExpertChat, ExpertChatMessage, ExpertTwin, User, UserStatus
from wi_expert.config import get_settings
from wi_expert.expert_onboarding import state

logger = logging.getLogger("wi_expert.expert_chats")

QUESTION_MAX_CHARS = 4000
TOPIC_MAX_CHARS = 120
TOPIC_WORDS = 6


class OpenChatError(Exception):
    """A refusal with a stable `code` and the HTTP status it maps to."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


def topic_from(question: str) -> str:
    """No LLM: the first words of the question ("family budget" style)."""
    words = re.sub(r"\s+", " ", question).strip().split(" ")
    return " ".join(words[:TOPIC_WORDS])[:TOPIC_MAX_CHARS]


async def get_or_create_twin(session: AsyncSession, expert_id: uuid.UUID) -> ExpertTwin:
    """One twin per expert, created the first time a chat with them opens.
    The savepoint keeps a concurrent creator (UNIQUE expert_id) from failing
    the whole transaction."""
    query = select(ExpertTwin).where(ExpertTwin.expert_id == expert_id)
    twin = (await session.execute(query)).scalar_one_or_none()
    if twin is not None:
        return twin
    try:
        async with session.begin_nested():
            twin = ExpertTwin(expert_id=expert_id)
            session.add(twin)
    except IntegrityError:
        return (await session.execute(query)).scalar_one()
    return twin


@dataclass
class OpenedChat:
    chat: ExpertChat
    # The question, saved as the user's message (with its `seq` and `created_at`).
    message: ExpertChatMessage
    # The chat already had its first twin reply started: this question is a follow-up
    # that nobody will answer until the user writes in the app, unless the twin is run now.
    followed_up: bool


async def open_chat(  # noqa: PLR0913 - one argument per fact of the chat
    session: AsyncSession,
    user_id: uuid.UUID,
    expert_id: uuid.UUID,
    question: str,
    expertise_id: str | None = None,
    topic: str | None = None,
) -> ExpertChat:
    """`open_chat_with_message` for the callers that only need the chat."""
    return (await open_chat_with_message(session, user_id, expert_id, question, expertise_id, topic)).chat


async def open_chat_with_message(  # noqa: PLR0913 - one argument per fact of the chat
    session: AsyncSession,
    user_id: uuid.UUID,
    expert_id: uuid.UUID,
    question: str,
    expertise_id: str | None = None,
    topic: str | None = None,
    *,
    held: bool = False,
) -> OpenedChat:
    """Opens (or reuses) the chat of this user with this expert and stores the
    question as the user's message. `held` (an expert card, suggest.py): the
    question is kept from the expert - no inbox row, no unread, no twin -
    until the person opens the chat (release_held), which sends every
    question held there, in order. Raises OpenChatError:

    - 404 user_not_found / expert_not_found
    - 409 expert_not_ready   (onboarding unfinished) / expert_blocked
    - 422 own_expert         (an expert can't consult themselves)
    - 422 validation         (empty or over-long question)
    - 422 expertise_not_offerable (R12: not theirs, not confirmed, or its
      credential is not verified)
    """
    question = question.strip()
    if not question or len(question) > QUESTION_MAX_CHARS:
        raise OpenChatError(422, "validation")
    user = await session.get(User, user_id)
    if user is None or user.status == UserStatus.DELETED:
        raise OpenChatError(404, "user_not_found")
    expert = await session.get(Expert, expert_id)
    if expert is None:
        raise OpenChatError(404, "expert_not_found")
    if expert.lifecycle == "onboarding":
        raise OpenChatError(409, "expert_not_ready")
    if expert.blocked_reason is not None:
        raise OpenChatError(409, "expert_blocked")
    if expert.user_id == user_id:
        raise OpenChatError(422, "own_expert")
    if expertise_id is not None and not state.offerable(await state.load(session, expert), expertise_id):
        raise OpenChatError(422, "expertise_not_offerable")

    twin = await get_or_create_twin(session, expert.id)
    chat = await _find_or_create_chat(session, ExpertChat(
        user_id=user_id, expert_id=expert.id, twin_id=twin.id, expertise_id=expertise_id,
        topic=(topic or "").strip()[:TOPIC_MAX_CHARS] or topic_from(question),
    ))
    if chat.expertise_id is None and expertise_id is not None:
        chat.expertise_id = expertise_id

    message = await _add_question(session, chat, question, held)
    logger.info("expert chat opened", extra={"chat_id": str(chat.id), "expert_id": str(expert.id),
                                             "expertise": expertise_id})
    return OpenedChat(chat, message, followed_up=chat.first_reply_at is not None)


async def _add_question(session: AsyncSession, chat: ExpertChat, question: str, held: bool) -> ExpertChatMessage:
    """The user's question in the chat. Held: it doesn't move the chat
    (nobody but its author can see it yet)."""
    message = ExpertChatMessage(chat_id=chat.id, sender="user", kind="text", body=question,
                                status="held" if held else "done")
    session.add(message)
    await session.flush()
    await session.refresh(message, ["created_at", "seq"])
    if not held:
        # The same clock as the message, so the ticks' watermarks compare cleanly.
        chat.last_message_at = message.created_at
    await session.flush()
    return message


async def release_held(session: AsyncSession, chat: ExpertChat) -> list[ExpertChatMessage]:
    """The person opened the chat: a question an expert card held for it
    reaches the expert now (owner, 2026-12-15: nothing goes to an expert
    before the person chooses to talk to them). Returns the released
    messages; the caller commits, then runs hooks.notify_saved for them."""
    held = list((await session.execute(
        select(ExpertChatMessage).where(ExpertChatMessage.chat_id == chat.id, ExpertChatMessage.status == "held")
        .order_by(ExpertChatMessage.seq).with_for_update()
    )).scalars())
    for message in held:
        message.status = "done"
    if held:
        await session.flush()
        chat.last_message_at = func.now()
        await session.flush()
        await session.refresh(chat, ["last_message_at"])
        logger.info("expert chat question released", extra={"chat_id": str(chat.id), "messages": len(held)})
    return held


async def _find_or_create_chat(session: AsyncSession, fresh: ExpertChat) -> ExpertChat:
    """The chat of this (user, expert) pair, or `fresh` saved as it."""
    query = select(ExpertChat).where(ExpertChat.user_id == fresh.user_id, ExpertChat.expert_id == fresh.expert_id)
    chat = (await session.execute(query)).scalar_one_or_none()
    if chat is not None:
        return chat
    try:
        async with session.begin_nested():
            session.add(fresh)
    except IntegrityError:
        # Lost the race on UNIQUE (user_id, expert_id): the other one's chat is the chat.
        return (await session.execute(query)).scalar_one()
    return fresh


# ---------------------------------------------------------------- short links

LINK_PATH = "/c/"
# secrets.token_urlsafe(16): 128 random bits, 22 characters of [A-Za-z0-9_-].
_TOKEN_BYTES = 16
# What a token may look like before it is hashed and looked up: anything else
# is unknown without touching the database.
_TOKEN_SHAPE = re.compile(r"[A-Za-z0-9_-]{16,64}")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_chat_link(session: AsyncSession, user_id: uuid.UUID, chat_id: uuid.UUID | None) -> str:
    """A new short link that signs `user_id` in and opens `chat_id` (the chat
    list if None): {PUBLIC_BASE_URL}/c/{token}. Only the token's SHA-256 is
    stored; the token itself exists only in the returned URL. Reusable until
    it expires (EXPERT_CHAT_LINK_TTL_HOURS). The user's expired links are
    swept on the way, so the table stays small."""
    app = get_settings().app
    now = datetime.now(UTC)
    await session.execute(delete(ChatLink).where(ChatLink.user_id == user_id, ChatLink.expires_at <= now))
    token = secrets.token_urlsafe(_TOKEN_BYTES)
    session.add(ChatLink(token_hash=_token_hash(token), user_id=user_id, chat_id=chat_id,
                         expires_at=now + timedelta(hours=app.expert_chat_link_ttl_hours)))
    await session.flush()
    logger.info("expert chat link created", extra={"user_id": str(user_id), "chat_id": str(chat_id)})
    return app.public_link(LINK_PATH + token)


@dataclass(frozen=True)
class LinkResolution:
    """What GET /c/{token} does. `user_id` set: sign this user in. Otherwise
    the link is unknown or no longer valid; `chat_id` is set when the link
    was real (so the login can come back to that chat)."""
    user_id: uuid.UUID | None
    chat_id: uuid.UUID | None
    reason: str  # for the logs: ok | unknown | expired | revoked | user_gone


async def resolve_chat_link(session: AsyncSession, token: str) -> LinkResolution:
    """Checks a short-link token. Valid means: known, not expired, created
    after the user's last sign-out everywhere (sessions_revoked_at ends the
    links too, not only the cookies), and the user still active. A valid
    link stamps last_used_at. Never raises on a bad token."""
    if not _TOKEN_SHAPE.fullmatch(token):
        return LinkResolution(None, None, "unknown")
    digest = _token_hash(token)
    link = await session.get(ChatLink, digest)
    # The lookup is by primary key; compare again in constant time so no
    # code path ever compares token material with ==.
    if link is None or not hmac.compare_digest(link.token_hash, digest):
        return LinkResolution(None, None, "unknown")
    now = datetime.now(UTC)
    if link.expires_at <= now:
        return LinkResolution(None, link.chat_id, "expired")
    user = await session.get(User, link.user_id)
    if user is None or user.status != UserStatus.ACTIVE:
        return LinkResolution(None, link.chat_id, "user_gone")
    if user.sessions_revoked_at is not None and link.created_at <= user.sessions_revoked_at:
        return LinkResolution(None, link.chat_id, "revoked")
    link.last_used_at = now
    return LinkResolution(user.id, link.chat_id, "ok")
