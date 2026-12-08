"""Which channel the current agent turn came from: WhatsApp (the webhook,
scheduled tasks, every caller before the Wi app) or the Wi app (web).

A turn from the app must never send anything on WhatsApp: its answer goes
back to the app. Three helpers deep inside a turn send on WhatsApp on their
own (the Google connect button, the LinkedIn template, the "Sent the email"
notice after the undo window); they ask is_web() and fall back to text in
the reply instead.

A context variable rather than a parameter: those helpers sit several calls
below the tools (not_connected_message is shared by every Google tool) and
LangGraph runs the tools in tasks that copy the caller's context, so the
value set by ainvoke_agent reaches them without threading it through every
signature. Default WHATSAPP: nothing changes for a caller that never sets it.
"""
import contextlib
from collections.abc import Iterator
from contextvars import ContextVar

WHATSAPP = "whatsapp"
WEB = "web"
CHANNELS = (WHATSAPP, WEB)

_current: ContextVar[str] = ContextVar("wi_agent_channel", default=WHATSAPP)


def current() -> str:
    return _current.get()


def is_web() -> bool:
    return _current.get() == WEB


@contextlib.contextmanager
def using(channel: str) -> Iterator[None]:
    """The channel of everything run inside the block (and of the tasks it starts)."""
    if channel not in CHANNELS:
        raise ValueError(f"unknown channel {channel!r}")
    token = _current.set(channel)
    try:
        yield
    finally:
        _current.reset(token)
