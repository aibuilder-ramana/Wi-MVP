"""Request and response types of /api/chats. Nothing here ever carries a phone number."""
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, SerializerFunctionWrapHandler, model_serializer

Role = Literal["user", "expert"]
Tick = Literal["sent", "delivered", "read_ai", "read_human"]
NeedsYouReason = Literal["starting_soon", "twin_cannot_answer", "unread_twin_paused", "booking_unconfirmed"]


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
    # The expert's Home (X11): only on the expert's rows and only with the flag.
    # None on everything else, and the serializer leaves them out then.
    needs_you: bool | None = None
    needs_you_reason: NeedsYouReason | None = None
    # The consultation behind "Starting soon" / "New booking to check".
    consultation_id: str | None = None

    @model_serializer(mode="wrap")
    def _drop_home_fields(self, handler: SerializerFunctionWrapHandler) -> Any:
        data = handler(self)
        if isinstance(data, dict) and data.get("needs_you") is None:
            data.pop("needs_you", None)
            data.pop("needs_you_reason", None)
            data.pop("consultation_id", None)
        return data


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
    # The Twin tab's badge (things to teach); 0 when training/calendar are off.
    to_teach: int = 0


class MeOut(BaseModel):
    user: MeUser
    is_expert: bool
    twin: MeTwin | None


class TodayConsultation(BaseModel):
    """One consultation booked for today, in the expert's zone (X11)."""
    chat_id: str
    title: str
    avatar: Avatar
    starts_at: datetime
    duration_minutes: int | None


class ChatsOut(BaseModel):
    chats: list[ChatSummary]
    # The expert's Home (X11): None (and left out) when the flag is off or the
    # caller is not the expert.
    today: list[TodayConsultation] | None = None

    @model_serializer(mode="wrap")
    def _drop_today(self, handler: SerializerFunctionWrapHandler) -> Any:
        data = handler(self)
        if isinstance(data, dict) and data.get("today") is None:
            data.pop("today", None)
        return data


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
    # The bare handle in the expert's public page address (/experts/@<handle>), public anyway:
    # the user's chat links to that page. Never the expert's id.
    slug: str | None = None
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


class ConsultationChangedEvent(BaseModel):
    """`consultation_changed`: a consultation was booked, seen or canceled.
    The Calendar and "Needs you" refetch; the id/status are a hint, not the data."""
    consultation_id: str
    chat_id: str | None
    status: Literal["booked", "canceled"]
