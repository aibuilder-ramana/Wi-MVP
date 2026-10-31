"""Public schemas for wi_nudges: the command envelope the agent tool
passes in and the reply (text + buttons + ids) that comes back out.
"""
import enum
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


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
    "undo", "settings", "confirm", "decline", "unknown",
]
Scope = Literal["occurrence", "series", "all", "unspecified"]


class ButtonSpec(BaseModel):
    id: str
    title: str


class NudgeReply(BaseModel):
    status: NudgeStatus
    text: str
    buttons: List[ButtonSpec] = Field(default_factory=list)
    nudge_id: Optional[str] = None
    occurrence_ids: List[str] = Field(default_factory=list)
    pending_action_id: Optional[str] = None


class NudgeCommand(BaseModel):
    """The typed envelope around the user's own words. `when_text` is the
    user's phrase verbatim ("tomorrow at 3", "every Friday") - the model
    never produces a timestamp; time_rules resolves it with the verified
    timezone and an injected "now".
    """
    action: Action
    request: str
    title: Optional[str] = None
    kind: Literal["todo", "event"] = "todo"
    when_text: Optional[str] = None
    target_text: Optional[str] = None
    scope: Scope = "unspecified"


@dataclass(frozen=True)
class NudgeContext:
    user_id: uuid.UUID
    from_number: str
    inbound_message_id: Optional[str]
    now: datetime  # timezone-aware UTC; injected so every rule is testable
