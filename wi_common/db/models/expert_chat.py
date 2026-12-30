"""Wi Experts chats: a user talks to an expert's AI twin (and to the expert in
person) inside the Wi app.

    users ──< expert_chats >── experts ──1:1── expert_twins
                  └──< expert_chat_messages
    users ──< chat_links          (short link that logs the user into a chat)
    users ──1:1── chat_list_prefs (the pin of the Wi agent chat)

One chat per (user, expert) pair: opening it again reuses the row. The twin is
created lazily the first time a chat with that expert is opened. Delivered and
read marks are watermarks per side (everything up to that time), not a row
per message: the ticks of a message are derived from them (see
wi_expert/expert_chats/rules.py). Everything cascades from users.id and
experts.id, so account deletion needs no extra code. Never log message text.
"""
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin
from .expert import _one_of

MESSAGE_SENDERS = ("user", "twin", "expert", "system")
MESSAGE_KINDS = ("text", "system", "slots")
# held: a question an expert card prepared, kept from the expert until the person opens the chat.
MESSAGE_STATUSES = ("done", "pending", "failed", "held")
# Messages the twin writes in one chat before it stops and the user books a
# call (owner, 2026-12-30: "after 10 messages").
TWIN_TURNS = 10
# Upper bound of twin_stop_at (the database check; old chats could grow to 12).
TWIN_STOP_AT_MAX = 12


class ExpertTwin(Base, UUIDMixin, TimestampMixin):
    """The AI twin of an expert, one per expert. Its id is the twin's own
    identifier. `enabled` is the expert's global pause."""
    __tablename__ = "expert_twins"

    expert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experts.id", ondelete="CASCADE"), nullable=False, unique=True,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ExpertChat(Base, UUIDMixin, TimestampMixin):
    """A conversation between one user and one expert (and the expert's twin)."""
    __tablename__ = "expert_chats"

    # The one who consults.
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experts.id", ondelete="CASCADE"), nullable=False)
    twin_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_twins.id", ondelete="CASCADE"), nullable=False)
    # Which expertise the chat was opened for, if any.
    expertise_id: Mapped[str | None] = mapped_column(
        ForeignKey("taxonomy_expertises.id", ondelete="RESTRICT"), nullable=True,
    )
    # "family budget": used in the twin's first reply.
    topic: Mapped[str] = mapped_column(String(120), nullable=False)

    # Per-chat twin toggle; the twin only answers while twin_effective().
    twin_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Messages the twin has written here.
    twin_turns: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)
    # The twin's last message in this chat. Moves to k + 6, once, if at its
    # message k < 6 it proposed the one-to-one because it couldn't answer.
    twin_stop_at: Mapped[int] = mapped_column(SmallInteger, default=TWIN_TURNS, nullable=False)
    twin_extended: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # When the first reply started: keeps it from being generated twice.
    first_reply_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    one_to_one_offered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Simulated booking (no calendar, no payment yet).
    booked_simulated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Orders the chat list.
    last_message_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), nullable=False,
    )
    # Pinned in each side's list.
    user_pinned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expert_pinned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Watermarks: how far each side has received / read. A message is
    # delivered or read by a side when its created_at <= the mark.
    user_delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    user_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expert_delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expert_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    twin_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("user_id", "expert_id", name="uq_expert_chats_user_expert"),
        CheckConstraint("twin_turns >= 0", name="ck_expert_chats_twin_turns"),
        CheckConstraint(f"twin_stop_at BETWEEN 1 AND {TWIN_STOP_AT_MAX}", name="ck_expert_chats_twin_stop_at"),
    )


# Newest first, per side's list.
Index("ix_expert_chats_user_last_message", ExpertChat.user_id, ExpertChat.last_message_at.desc())
Index("ix_expert_chats_expert_last_message", ExpertChat.expert_id, ExpertChat.last_message_at.desc())


class ExpertChatMessage(Base, UUIDMixin):
    """One message of a chat. Append-only apart from the twin's own row
    going pending → done / failed."""
    __tablename__ = "expert_chat_messages"

    # Total order and pagination (after_seq, before_seq); a clock can tie.
    seq: Mapped[int] = mapped_column(BigInteger, Identity(), nullable=False)
    chat_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_chats.id", ondelete="CASCADE"), nullable=False)
    sender: Mapped[str] = mapped_column(String(8), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # Markdown (twin) or plain text; the API caps user/expert text at 4,000 characters.
    body: Mapped[str] = mapped_column(Text, nullable=False)
    # system: {"event": "twin_paused" | "twin_resumed" | "twin_done" | "booked", ...};
    # slots: {"duration": 45, "options": [{"id", "starts_at"}], "picked": null};
    # twin: {"offer_one_to_one": true}.
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    # Only the twin uses pending (generating: the front shows the spinner) and failed.
    status: Mapped[str] = mapped_column(String(10), default="done", nullable=False)
    # Sent by the client: makes a retried send idempotent.
    client_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()"), nullable=False,
    )

    __table_args__ = (
        CheckConstraint(_one_of("sender", MESSAGE_SENDERS), name="ck_expert_chat_messages_sender"),
        CheckConstraint(_one_of("kind", MESSAGE_KINDS), name="ck_expert_chat_messages_kind"),
        CheckConstraint(_one_of("status", MESSAGE_STATUSES), name="ck_expert_chat_messages_status"),
        UniqueConstraint("chat_id", "client_id", name="uq_expert_chat_messages_client_id"),
        Index("ix_expert_chat_messages_chat_seq", "chat_id", "seq"),
    )


class ChatLink(Base):
    """Short link that logs a user into a chat (or the list, chat_id null).
    Only the SHA-256 of the token is stored, never the token."""
    __tablename__ = "chat_links"

    # SHA-256 hex of the token.
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    chat_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("expert_chats.id", ondelete="CASCADE"), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()"), nullable=False,
    )


class ChatListPref(Base):
    """Per-user list settings. Today only the pin of the Wi agent chat,
    which is not a row of expert_chats."""
    __tablename__ = "chat_list_prefs"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    wi_pinned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
