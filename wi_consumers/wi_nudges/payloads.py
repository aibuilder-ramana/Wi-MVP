"""Button payload codec. Every nudge button carries a short, immutable
payload of the form `nudge:<action>:<id>[:<arg>]`, small enough for a
template quick-reply payload and parsed identically whether it arrives as
a template tap (message.type == "button") or a session reply
(interactive.button_reply.id).

Payloads carry no version: a tap is valid when its action is legal from
the occurrence's current state (see state_machine), so "Done" on the
original message still works after the user snoozed it.
"""
from dataclasses import dataclass
from typing import Optional

PREFIX = "nudge"
MAX_PAYLOAD_LENGTH = 128

# done/ack/skip/undo act on an occurrence; snz opens the snooze choices;
# snzto applies one (arg = 1h | tm9 | pick); ask opens a conversation about
# it; cf resolves a pending confirmation (id = pending action id,
# arg = y | n | 1 | 2).
ACTIONS = frozenset({"done", "ack", "skip", "snz", "snzto", "ask", "undo", "cf"})


@dataclass(frozen=True)
class Payload:
    action: str
    id: str
    arg: Optional[str] = None


def encode(action: str, id: str, arg: Optional[str] = None) -> str:
    if action not in ACTIONS:
        raise ValueError(f"unknown nudge action {action!r}")
    payload = f"{PREFIX}:{action}:{id}" + (f":{arg}" if arg else "")
    if len(payload) > MAX_PAYLOAD_LENGTH:
        raise ValueError("nudge button payload too long")
    return payload


def decode(raw: str) -> Optional[Payload]:
    parts = (raw or "").split(":")
    if len(parts) not in (3, 4) or parts[0] != PREFIX or parts[1] not in ACTIONS or not parts[2]:
        return None
    return Payload(parts[1], parts[2], parts[3] if len(parts) == 4 else None)


def is_nudge_payload(raw: str) -> bool:
    return (raw or "").startswith(PREFIX + ":")
