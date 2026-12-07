"""Request and response types of /api/chats (plan: martin-docs/plan-chats,
01-tecnica.md §5.1). Nothing here ever carries a phone number."""
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

Role = Literal["user", "expert"]
Tick = Literal["sent", "delivered", "read_ai", "read_human"]


class Avatar(BaseModel):
    url: str | None
    initials: str


class LastMessage(BaseModel):
    preview: str
    # "wi" and a null `at` only on the fixed preview of the Wi agent row (until E18).
    sender: Literal["user", "twin", "expert", "system", "wi"]
    at: datetime | None
    # Only on my own messages: what the receiver did with it.
    ticks: Tick | None


class TwinBrief(BaseModel):
    """Only on chats where I am the expert."""
    # This chat's own switch (what the header toggle shows).
    enabled: bool
    # The expert's global pause (the switch of the Twin area).
    global_enabled: bool
    # Both switches on and the twin still has messages left in this chat.
    effective: bool


class ChatSummary(BaseModel):
    id: str  # a UUID, or "wi" for the agent's chat
    kind: Literal["expert", "wi"]
    role: Role
    title: str
    subtitle: str | None
    avatar: Avatar
    last_message: LastMessage | None
    unread: int
    pinned_at: datetime | None
    twin: TwinBrief | None
    you_asked: bool


class Message(BaseModel):
    id: str
    seq: int
    sender: Literal["user", "twin", "expert", "system"]
    kind: Literal["text", "system", "slots"]
    body: str
    meta: dict[str, Any]
    status: Literal["done", "pending", "failed"]
    created_at: datetime
    ticks: Tick | None
    mine: bool


class ExpertParty(BaseModel):
    first_name: str
    name: str
    headline: str | None
    avatar: Avatar


class UserParty(BaseModel):
    # None when the user never gave a name: the avatar then reads "WU" (P4).
    first_name: str | None
    name: str | None
    avatar: Avatar


class TwinDetail(BaseModel):
    id: str
    # The expert's global pause / this chat's switch / twin messages so far.
    enabled: bool
    chat_enabled: bool
    turns: int
    effective: bool


class ChatDetail(BaseModel):
    chat: ChatSummary
    expert: ExpertParty
    user: UserParty
    twin: TwinDetail
    messages: list[Message]
    has_more: bool


class MessagesPage(BaseModel):
    messages: list[Message]
    has_more: bool


class MeUser(BaseModel):
    id: str
    first_name: str | None
    name: str | None
    avatar: Avatar


class MeTwin(BaseModel):
    # None until the first chat with this expert exists (the twin is created then).
    id: str | None
    enabled: bool


class MeOut(BaseModel):
    user: MeUser
    is_expert: bool
    twin: MeTwin | None


class ChatsOut(BaseModel):
    chats: list[ChatSummary]


class TwinChatOut(BaseModel):
    chat: ChatSummary
    # The system message the change wrote, if it wrote one.
    message: Message | None


class TwinGlobalOut(BaseModel):
    twin: MeTwin
    # The chats whose own switch or effective state changed.
    chats: list[ChatSummary]


class SendIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: str
    client_id: str


class ReadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    through_seq: int


class PinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[str]
    pinned: bool


class TwinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
