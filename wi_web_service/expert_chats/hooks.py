"""Extension points of the chat API, run after a transaction committed. Today
they publish the real-time events (events.py) and start the twin (twin.py)."""
import logging
from collections.abc import Iterable

from wi_common.db.models import ExpertChat, ExpertChatMessage

from . import events, twin

logger = logging.getLogger("wi_web_service.expert_chats")


async def on_message_saved(chat: ExpertChat, message: ExpertChatMessage) -> None:
    """Called once for every message saved (a user's or expert's text, the
    system lines of twin toggles and of the expert replying personally, the
    twin's own replies), after its transaction committed and never for an
    idempotent repeat of a send.

    Events: `message` and `chat` to both sides, and `ticks` when the receiver
    is online (events.message_saved). Twin: it starts when the message is the
    user's and the twin is effective (here: the chat's own switch and its
    messages left; twin.begin also checks the global switch, under the chat's
    lock).
    """
    await events.message_saved(chat.id, message)
    if (message.sender == "user" and message.kind == "text" and message.status == "done"
            and chat.twin_enabled and chat.twin_turns < chat.twin_stop_at):
        twin.start(chat.id)


async def notify_saved(chat: ExpertChat, messages: Iterable[ExpertChatMessage]) -> None:
    """Runs the hook for each message. The data is already committed, so a
    failing hook is logged (ids only, never text) and does not fail the request."""
    for message in messages:
        try:
            await on_message_saved(chat, message)
        except Exception:
            logger.exception("on_message_saved failed", extra={"chat_id": str(chat.id), "message_id": str(message.id)})
