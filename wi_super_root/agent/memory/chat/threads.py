"""Which conversation thread a turn reads and writes (owner, 2026-12-14: the
website and WhatsApp are two conversations - WhatsApp can't show what was
typed on the web).

    WhatsApp   thread_id = str(user_id)          (the account's thread since the start)
    website    thread_id = "web-" + str(user_id)

Everything about the person stays shared, whichever channel it came from:
preferences, memories, identity (agent/memory/ - Postgres, per user), the
waiting list, reminders, expert chats and problems. Only the words of the
conversation are per channel.

The channel is set once for a turn (on_channel) and every thread read or
write during it follows (thread_id_for); outside a turn it is WhatsApp.
"""
import contextlib
import uuid
from collections.abc import Iterator
from contextvars import ContextVar

WEB, WHATSAPP = "web", "whatsapp"
WEB_PREFIX = "web-"

_channel: ContextVar[str] = ContextVar("wi_chat_channel", default=WHATSAPP)


def thread_id_for(user_id: uuid.UUID, channel: str | None = None) -> str:
    """The thread of `user_id` on `channel` (default: this turn's channel)."""
    return f"{WEB_PREFIX}{user_id}" if (channel or _channel.get()) == WEB else str(user_id)


def all_threads(user_id: uuid.UUID) -> tuple[str, str]:
    """Both of the account's threads (account deletion removes both)."""
    return thread_id_for(user_id, WHATSAPP), thread_id_for(user_id, WEB)


def account_of(thread_id: str) -> uuid.UUID | None:
    """The account a thread belongs to, or None for anything else (the
    pre-signup threads keyed by phone, removed 2026-12-06)."""
    raw = thread_id[len(WEB_PREFIX):] if thread_id.startswith(WEB_PREFIX) else thread_id
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


@contextlib.contextmanager
def on_channel(channel: str) -> Iterator[None]:
    """Every thread read or write inside belongs to `channel`."""
    token = _channel.set(channel)
    try:
        yield
    finally:
        _channel.reset(token)
