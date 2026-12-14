"""What Wi keeps about a user beyond their account (docs/agent/MEMORY_DESIGN.md):

    user_preferences  preferences.md - how Wi should treat them: "Reply in
                      Hindi", "Keep answers short", "Vegetarian". Few, and
                      sent with every message. One row per preference key;
                      a change overwrites it.
    user_memories     memory.md - facts about their life: "Daughter Anya
                      is 7", "Anniversary is 3 March". Many, and sent only
                      when they match the message. A change keeps the old
                      version as history. Short-term ones ("In Delhi until
                      Fri 12 Dec") carry expires_at and end on their own.

Who they are (name, phone, time zone, city, LinkedIn) is identity: the users
table. Who Wi is, is soul: the system prompt in code.

Both come only from what the user says to Wi, or approves in Claude or
ChatGPT through Wi's connector - never from Gmail, Calendar or any tool
result (MEMORY_DESIGN hard rule 1). All three tables cascade with the user.

    user_profile_imports  the "about me" summary an assistant (Claude,
                          ChatGPT) wrote from what it knows of the user and
                          sent with their approval. One per user and
                          assistant; a new one replaces it.
"""
import uuid
from datetime import datetime

from sqlalchemy import Computed, DateTime, ForeignKey, Index, Integer, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin

# "explicit": the user said it to Wi; "consolidated": the nightly job (P3);
# "claude" / "chatgpt": the user approved it in that assistant, which sent it
# through Wi's connector (user_profile_imports).
MEMORY_SOURCES = ("explicit", "consolidated", "claude", "chatgpt", "assistant")

# source_ref - the one thing it came from, to trace a wrong fact back:
# "explicit": the id of the user's chat message (wi<epoch ms>-..., so it
# also says when); "claude" / "chatgpt": the user_profile_imports row id;
# None for older rows and the nightly job. Not a foreign key: chat
# messages live in the LangGraph checkpoint and age out after 30 days,
# while the fact stays.


class UserPreference(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "user_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # What it is about, lowercase snake_case ("language", "diet", "tone").
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    # As it goes into the prompt, at most ~200 characters.
    text: Mapped[str] = mapped_column(String(300), nullable=False)
    source: Mapped[str] = mapped_column(String(20), default="explicit", nullable=False)
    # Where this text came from (see source_ref above); a change takes the new one's.
    source_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_user_preferences_user_key"),)


class UserMemory(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "user_memories"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    text: Mapped[str] = mapped_column(String(300), nullable=False)
    # Supersession key: a new memory with the same key replaces the old one
    # ("person:anya", "anniversary"). Lowercase snake_case.
    key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    importance: Mapped[int] = mapped_column(SmallInteger, default=5, nullable=False)
    # Short phrases that should recall it, comma-separated ("school, Anya").
    triggers: Mapped[str | None] = mapped_column(String(300), nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="explicit", nullable=False)
    # Where it came from (see source_ref above).
    source_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    valid_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()"), nullable=False,
    )
    # Set when a newer memory replaced it (active memories have none).
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user_memories.id", ondelete="SET NULL"), nullable=True,
    )
    # A short-term fact ("In Delhi until Fri 12 Dec") ends at the end of that
    # day in the user's time zone; after it, recall skips it and the
    # retention sweep deletes it. None: lasting.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_recalled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recall_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # Keyword search over the memory and its triggers.
    search: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english'::regconfig, text || ' ' || coalesce(triggers, ''))", persisted=True),
        nullable=True,
    )

    __table_args__ = (
        Index("ix_user_memories_user_active", "user_id", postgresql_where=sql_text("valid_to IS NULL")),
        Index("ix_user_memories_search", "search", postgresql_using="gin"),
    )


class UserProfileImport(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "user_profile_imports"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # Which assistant sent it: "claude", "chatgpt" or "assistant".
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    # The summary as the user approved it, at most SUMMARY_MAX characters.
    summary: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (UniqueConstraint("user_id", "source", name="uq_user_profile_imports_user_source"),)
