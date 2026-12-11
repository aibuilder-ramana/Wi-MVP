"""Pure rules of the Wi Experts chats: when the twin may answer, when it
stops, which ticks a message shows and what is unread. No I/O, so they are
cheap to test and the same everywhere they are used.
"""
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from wi_common.db.models.expert_chat import TWIN_TURNS, ExpertChat, ExpertChatMessage, ExpertTwin

Tick = Literal["sent", "delivered", "read_ai", "read_human"]
Side = Literal["user", "expert"]


def twin_effective(chat: ExpertChat, twin: ExpertTwin) -> bool:
    """The twin answers only if its global switch, this chat's switch and its
    message budget in this chat all allow it."""
    return twin.enabled and chat.twin_enabled and chat.twin_turns < chat.twin_stop_at


@dataclass(frozen=True)
class TwinMessagePlan:
    """What to do after the twin's message number `n` is saved."""

    # Mark the message meta.offer_one_to_one (the "Book a consultation" button).
    offer_one_to_one: bool
    # The twin's last message in this chat: the server appends the fixed
    # one-to-one proposal and a `twin_done` system message
    # ("{First name} will reply personally.").
    finish: bool
    twin_stop_at: int
    twin_extended: bool


def plan_twin_message(*, n: int, twin_stop_at: int, twin_extended: bool, cannot_answer: bool) -> TwinMessagePlan:
    """Decide the effects of the twin's message `n` (1-based: twin_turns after
    counting it). `cannot_answer`: the model flagged that it could not answer
    well and proposes the one-to-one.

    - Flagged before the initial budget is used up, and not extended yet: the
      chat gets TWIN_TURNS more messages (stop at n + 6), once.
    - Flagged otherwise: it proposes the one-to-one, nothing is extended.
    - Reaching twin_stop_at: the last message always proposes and finishes.
    """
    if cannot_answer and n < TWIN_TURNS and not twin_extended:
        twin_stop_at = n + TWIN_TURNS
        twin_extended = True
    finish = n >= twin_stop_at
    return TwinMessagePlan(
        offer_one_to_one=cannot_answer or finish,
        finish=finish,
        twin_stop_at=twin_stop_at,
        twin_extended=twin_extended,
    )


def _reached(mark: datetime | None, created_at: datetime) -> bool:
    return mark is not None and mark >= created_at


def ticks_for(chat: ExpertChat, message: ExpertChatMessage) -> Tick | None:
    """The tick the sender of `message` sees; None for system messages.

    A user's message: read by a person (the expert) > read by the twin >
    delivered > sent. A twin's or expert's message: read by the user (a
    person) > delivered > sent.
    """
    t = message.created_at
    if message.sender == "user":
        if _reached(chat.expert_read_at, t):
            return "read_human"
        if _reached(chat.twin_read_at, t):
            return "read_ai"
        return "delivered" if _reached(chat.expert_delivered_at, t) else "sent"
    if message.sender in ("twin", "expert"):
        if _reached(chat.user_read_at, t):
            return "read_human"
        return "delivered" if _reached(chat.user_delivered_at, t) else "sent"
    return None


def unread_for(chat: ExpertChat, messages: Iterable[ExpertChatMessage], side: Side) -> int:
    """Messages `side` has not read: for the user, finished messages from the
    twin or the expert; for the expert, the user's messages."""
    if side == "user":
        mark = chat.user_read_at
        return sum(
            1 for m in messages
            if m.sender in ("twin", "expert") and m.status == "done" and (mark is None or m.created_at > mark)
        )
    mark = chat.expert_read_at
    return sum(1 for m in messages if m.sender == "user" and (mark is None or m.created_at > mark))
