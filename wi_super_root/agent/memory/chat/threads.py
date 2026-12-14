"""Which conversation thread a turn reads and writes (owner, 2026-12-14: the
website and WhatsApp are separate conversations - WhatsApp can't show what
was typed on the web - and the website has many chats, one per problem).

    WhatsApp      thread_id = str(user_id)          (the account's thread since the start)
    a web chat    thread_id = "web-" + str(chat_id)  (the chat is a `problems` row, channel "web")

A web chat's thread is keyed by the chat, not the user: who owns it is the
problems row (so an account merge just moves the rows).

Everything about the person stays shared, whichever chat or channel it came
from: preferences, memories, identity (agent/memory/ - Postgres, per user),
the waiting list, reminders and expert chats. Only the words of each
conversation are its own.

The channel (and, on the web, the chat) is set once for a turn (on_channel)
and every thread read or write during it follows (thread_id_for); outside a
turn it is WhatsApp.
"""
import contextlib
import uuid
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass

WEB, WHATSAPP = "web", "whatsapp"
WEB_PREFIX = "web-"


@dataclass(frozen=True)
class Channel:
    name: str = WHATSAPP
    chat_id: uuid.UUID | None = None      # the web chat, on the website


_channel: ContextVar[Channel | None] = ContextVar("wi_chat_channel", default=None)   # None: WhatsApp


def web_thread(chat_id: uuid.UUID) -> str:
    return f"{WEB_PREFIX}{chat_id}"


def thread_id_for(user_id: uuid.UUID) -> str:
    """This turn's thread: the web chat's on the website, else the account's WhatsApp thread."""
    current = _channel.get()
    if current is not None and current.name == WEB and current.chat_id is not None:
        return web_thread(current.chat_id)
    return str(user_id)


def on_web() -> bool:
    """This turn is on the website: its reply goes back to the page, nothing is sent on WhatsApp."""
    current = _channel.get()
    return current is not None and current.name == WEB


def current_web_chat() -> uuid.UUID | None:
    current = _channel.get()
    return current.chat_id if current is not None and current.name == WEB else None


def web_chat_of(thread_id: str) -> uuid.UUID | None:
    """The web chat a thread belongs to, or None (a WhatsApp or other thread)."""
    if not thread_id.startswith(WEB_PREFIX):
        return None
    try:
        return uuid.UUID(thread_id[len(WEB_PREFIX):])
    except ValueError:
        return None


def whatsapp_account_of(thread_id: str) -> uuid.UUID | None:
    """The account whose WhatsApp thread this is, or None."""
    try:
        return uuid.UUID(thread_id)
    except ValueError:
        return None


@contextlib.contextmanager
def on_channel(name: str, chat_id: uuid.UUID | None = None) -> Iterator[None]:
    """Every thread read or write inside belongs to this channel (and web chat)."""
    token = _channel.set(Channel(name, chat_id))
    try:
        yield
    finally:
        _channel.reset(token)
