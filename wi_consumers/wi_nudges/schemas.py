"""Public schemas for wi_nudges: the command envelope the agent tool
passes in and the reply (text + buttons + ids) that comes back out.
"""
import enum
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from llm_gateway.usage import LLMUsage

# The model call wi_nudges is given (it never builds a client itself):
# (system prompt, user prompt, who and what it is for) -> reply text.
LlmComplete = Callable[[str, str, LLMUsage], Awaitable[str]]


class NudgeStatus(str, enum.Enum):
    COMPLETED = "completed"
    NEEDS_CLARIFICATION = "needs_clarification"
    NEEDS_CONFIRMATION = "needs_confirmation"
    LISTED = "listed"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    TEMPORARILY_UNAVAILABLE = "temporarily_unavailable"


Action = Literal[
    "create", "list", "modify", "snooze", "complete", "cancel", "skip", "pause", "resume",
    "undo", "settings", "unknown",
]
Scope = Literal["occurrence", "series", "all", "unspecified"]


class ButtonSpec(BaseModel):
    id: str
    title: str


class NudgeReply(BaseModel):
    status: NudgeStatus
    text: str
    buttons: list[ButtonSpec] = Field(default_factory=list)
    nudge_id: str | None = None
    occurrence_ids: list[str] = Field(default_factory=list)
    pending_action_id: str | None = None


class NudgeCommand(BaseModel):
    """The typed envelope around the user's own words. `when_text` is the
    user's phrase verbatim ("tomorrow at 3", "every Friday") - the model
    never produces a timestamp; reading.py reads it and time_rules places it with the verified
    timezone and an injected "now".
    """
    action: Action
    request: str
    title: str | None = None
    kind: Literal["todo", "event", "task"] = "todo"
    when_text: str | None = None
    target_text: str | None = None
    scope: Scope = "unspecified"


@dataclass(frozen=True)
class NudgeContext:
    user_id: uuid.UUID
    from_number: str
    inbound_message_id: str | None
    now: datetime  # timezone-aware UTC; injected so every rule is testable
