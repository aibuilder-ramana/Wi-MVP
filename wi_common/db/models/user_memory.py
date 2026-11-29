"""What Wi remembers about a user - docs/MEMORY_DESIGN.md layers 1 and 2.

Three kinds, one table:
    profile    who they are ("Vegetarian", "Has a daughter, Anya, 7")
    directive  how Wi should behave for them ("Reply in Hindi")
    fact       something they told Wi ("Anya's school is in Koramangala")

Profile and directives go into every prompt; facts only when they match the
message. Memory comes from what the user says to Wi only, never from Gmail,
Calendar or any tool result (MEMORY_DESIGN hard rule 1).

A change is not an overwrite: the old row gets valid_to and superseded_by,
the new row is active (valid_to IS NULL). "Forget" deletes the row and every
row it replaced. Rows cascade with the user.
"""
import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Computed, DateTime, ForeignKey, Index, Integer, SmallInteger, String
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin

MEMORY_KINDS = ("profile", "directive", "fact")
MEMORY_SOURCES = ("explicit", "consolidated", "profile_import")


class UserMemory(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "user_memories"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # At most ~200 characters (MEMORY_DESIGN 4.3); the column allows a little more.
    text: Mapped[str] = mapped_column(String(300), nullable=False)
    # Supersession key: a new active memory with the same key replaces the
    # old one ("home_city", "language", "person:anya"). Lowercase snake_case.
    key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    importance: Mapped[int] = mapped_column(SmallInteger, default=5, nullable=False)
    # Short phrases that should recall a fact, comma-separated ("school, Anya").
    triggers: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # "explicit" (the user said "remember"), "consolidated" (the nightly job, P3).
    source: Mapped[str] = mapped_column(String(20), default="explicit", nullable=False)
    valid_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()"), nullable=False,
    )
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user_memories.id", ondelete="SET NULL"), nullable=True,
    )
    last_recalled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recall_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # Keyword search over the memory and its triggers (facts matched per turn).
    search: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english'::regconfig, text || ' ' || coalesce(triggers, ''))", persisted=True),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint("kind IN ('profile', 'directive', 'fact')", name="ck_user_memories_kind"),
        Index("ix_user_memories_user_active", "user_id", "kind", postgresql_where=sql_text("valid_to IS NULL")),
        Index("ix_user_memories_search", "search", postgresql_using="gin"),
    )

