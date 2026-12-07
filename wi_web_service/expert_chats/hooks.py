"""Extension points of the chat API. E05 (real-time events) and E07 (the
twin) fill these in; today they do nothing."""
import logging
from collections.abc import Iterable

from wi_common.db.models import ExpertChat, ExpertChatMessage

logger = logging.getLogger("wi_web_service.expert_chats")


async def on_message_saved(chat: ExpertChat, message: ExpertChatMessage) -> None:
    """Called once for every message the API saves (a user's or expert's text,
    and the system messages of twin toggles and of P2), after its transaction
    committed and never for an idempotent repeat of a send.

    E05 publishes the `message` event here; E07 starts the twin when the
    message is the user's and the twin is effective. Empty in E04.
    """


async def notify_saved(chat: ExpertChat, messages: Iterable[ExpertChatMessage]) -> None:
    """Runs the hook for each message. The data is already committed, so a
    failing hook is logged (ids only, never text) and does not fail the request."""
    for message in messages:
        try:
            await on_message_saved(chat, message)
        except Exception:
            logger.exception("on_message_saved failed", extra={"chat_id": str(chat.id), "message_id": str(message.id)})
