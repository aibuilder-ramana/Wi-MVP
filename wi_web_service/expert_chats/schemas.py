"""Request and response types of /api/chats. Nothing here ever carries a phone number."""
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
    # "wi" and a null `at` only on the fixed preview of the Wi agent row.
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
    # The id the sender gave it: only on my own messages, so the front can match its
    # optimistic bubble with the saved one without comparing text. null on everything else.
    client_id: str | None = None


class ExpertParty(BaseModel):
    first_name: str
    name: str
    headline: str | None
    avatar: Avatar


class UserParty(BaseModel):
    # None when the user never gave a name: the avatar then reads "WU".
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


class TypingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # false: I stopped (sent, cleared the box). Only `true` is throttled.
    on: bool = True


class ExpertiseOut(BaseModel):
    id: str
    name: str


class OfferingOut(BaseModel):
    duration_minutes: int
    # Ready to show: "₹1,500", "$40", "$40.50".
    price: str
    price_minor: int
    currency: str


class ExpertProfileOut(BaseModel):
    """GET /{id}/expert: the public profile only."""
    first_name: str
    name: str
    headline: str | None
    city: str | None
    years_experience: int | None
    about: str | None
    avatar: Avatar
    # The real person was verified by Wi (lifecycle silver or gold): one badge, "Verified by Wi".
    verified: bool
    # Only the expertises Wi backs: no credential needed, or a verified one. No badge each.
    expertises: list[ExpertiseOut]
    offerings: list[OfferingOut]


class ConsultationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    duration_minutes: int


class ConsultationOut(BaseModel):
    """The twin's pending bubble; its text and the slots message follow as events."""
    message: Message


class PickIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    option_id: str


class PickOut(BaseModel):
    # The slots message with `meta.picked` set, and the `booked` system line.
    slots: Message
    booked: Message


# ---------------------------------------------------------------- events of GET /api/chats/events

class ArriveOut(BaseModel):
    """POST /{id}/arrive: whether this call started the twin's first reply,
    and its pending bubble (the spinner) when it did."""
    started: bool
    message: Message | None


class MessageEvent(BaseModel):
    """`message`: a message was saved or finished, as the receiver's GET would show it."""
    chat_id: str
    message: Message


class TicksEvent(BaseModel):
    """`ticks`: the delivered / read marks of a chat moved. The front derives
    the ticks of its own messages (and of the list's last message) with the
    rule of rules.py (ticks_for)."""
    chat_id: str
    user_delivered_at: datetime | None
    user_read_at: datetime | None
    expert_delivered_at: datetime | None
    expert_read_at: datetime | None
    twin_read_at: datetime | None


class TypingEvent(BaseModel):
    """`typing`: the other side is (or stopped) writing. Not repeated more than
    once per 3 s while it goes on: the front hides it a few seconds after the last one."""
    chat_id: str
    who: Literal["user", "expert", "twin", "wi"]
    on: bool


class ChatEvent(BaseModel):
    """`chat`: a row of my list changed (last message, unread, pin, twin)."""
    chat: ChatSummary


# ---------------------------------------------------------------- the Wi agent's chat (E18)

class WiButton(BaseModel):
    id: str
    title: str


class WiCard(BaseModel):
    """An action the front draws as a card ("connect_google": asks for a fresh link when tapped)."""
    type: Literal["action"]
    action: str
    title: str


class WiMessage(BaseModel):
    """One bubble of the chat with the Wi agent (`chat_id` "wi"): the same
    conversation the user has with Wi on WhatsApp, as wi-super-root derives it
    from the agent's thread (wi_super_root/web_chat.py). `text_md` is Markdown.
    `at` is exact for the user's messages; Wi's replies carry the time of the
    question they answer (`at_exact` false), and very old ones may have none."""
    id: str
    role: Literal["user", "wi"]
    text_md: str
    at: datetime | None
    at_exact: bool
    # typed | tap (a button) | scheduled (Wi's answer to a scheduled task); null on Wi's replies.
    source: Literal["typed", "tap", "scheduled"] | None = None
    # Reply buttons: tapping one sends its `id` as `button_id`. The front keeps only
    # the last group of Wi's buttons active.
    buttons: list[WiButton] = []
    cards: list[WiCard] = []
    # Shown once (not in the history): what the agent sent that its thread does not keep.
    ephemeral: bool = False
    # Only the user's own message, while the agent works on it: pending, then done or failed.
    status: Literal["done", "pending", "failed"] = "done"
    client_id: str | None = None
    # Why a pending message failed: the agent was busy with another message (try
    # again in a minute) or the turn failed.
    error: Literal["agent_busy", "failed"] | None = None


class WiMessagesPage(BaseModel):
    """GET /api/chats/wi/messages: oldest first; `next_before` pages back."""
    messages: list[WiMessage]
    has_more: bool
    next_before: str | None = None
    # Messages older than 30 days were summarized away: the front shows a separator.
    older_summarized: bool = False


class WiSendIn(BaseModel):
    """Exactly one of `text` (1-4000 after trimming) or `button_id` (a button of Wi's).
    `button_title` is the title of the tapped button, for its bubble."""
    model_config = ConfigDict(extra="forbid")

    client_id: str
    text: str | None = None
    button_id: str | None = None
    button_title: str | None = None


class WiTurn(BaseModel):
    """What wi-super-root answers for one message (POST /internal/agent/message)."""
    status: Literal["ok", "timeout", "failed"]
    user_message: WiMessage
    messages: list[WiMessage]


class WiMessageEvent(BaseModel):
    """`message` on the Wi chat: a bubble of the user or of Wi, new or finished
    (the user's pending one comes back done or failed, matched by `client_id`)."""
    chat_id: Literal["wi"]
    message: WiMessage
