"""Pure rules of the Wi Experts chats: when the twin may answer, when it
stops, which ticks a message shows and what is unread. No I/O, so they are
cheap to test and the same everywhere they are used.
"""
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from wi_common.db.models.expert_chat import ExpertChat, ExpertChatMessage, ExpertTwin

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
    # one-to-one proposal and a `twin_done` system message, and the user's
    # message box closes (chat_closed_for_user) until a call is booked.
    finish: bool
    twin_stop_at: int


def plan_twin_message(*, n: int, twin_stop_at: int, asks_questions: bool, cannot_answer: bool) -> TwinMessagePlan:
    """Decide the effects of the twin's message `n` (1-based: twin_turns after
    counting it). Owner, 2026-12-30: the twin clarifies first; the chat moves
    to "Book a consultation" (and free text closes) when

    - the reply asks no more clarifying questions (it gave its answer),
    - the model flagged it can't answer well here (`cannot_answer`), or
    - this is the twin's last message (twin_stop_at, TWIN_TURNS for new chats).
    """
    finish = n >= twin_stop_at or not asks_questions or cannot_answer
    return TwinMessagePlan(offer_one_to_one=finish, finish=finish, twin_stop_at=n if finish else twin_stop_at)


def chat_closed_for_user(chat: ExpertChat) -> bool:
    """The twin said its last message and no call is booked: the user books a
    call to continue (owner, 2026-12-30), the message box is closed. Not once
    the expert wrote here themselves (their reply turns this chat's twin off):
    they chose to keep talking (owner, 2026-12-31)."""
    return 0 < chat.twin_turns >= chat.twin_stop_at and chat.booked_simulated_at is None and chat.twin_enabled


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
