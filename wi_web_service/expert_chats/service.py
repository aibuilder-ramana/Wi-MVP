"""Opening a chat between a user and an expert (plan: martin-docs/plan-chats,
01-tecnica.md §2, E02). Until the engine exists, our team picks the expert by
hand (user-to-experts R15) through POST /internal/expert-chats/open; the same
function will serve the engine later.

Callers own the session and the transaction. Never log message text or phones.
"""
import logging
import re
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Expert, ExpertChat, ExpertChatMessage, ExpertTwin, User, UserStatus
from wi_web_service.expert_onboarding import state

logger = logging.getLogger("wi_web_service.expert_chats")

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


async def open_chat(  # noqa: PLR0913 - the signature fixed in 01-tecnica.md
    session: AsyncSession,
    user_id: uuid.UUID,
    expert_id: uuid.UUID,
    question: str,
    expertise_id: str | None = None,
    topic: str | None = None,
) -> ExpertChat:
    """Opens (or reuses) the chat of this user with this expert and stores the
    question as the user's message. Raises OpenChatError:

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

    message = ExpertChatMessage(chat_id=chat.id, sender="user", kind="text", body=question, status="done")
    session.add(message)
    await session.flush()
    await session.refresh(message, ["created_at"])
    # The same clock as the message, so the ticks' watermarks compare cleanly.
    chat.last_message_at = message.created_at
    await session.flush()
    logger.info("expert chat opened", extra={"chat_id": str(chat.id), "expert_id": str(expert.id),
                                             "expertise": expertise_id})
    return chat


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
