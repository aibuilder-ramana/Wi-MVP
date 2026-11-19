"""NOTHING WRITES THIS TABLE ANY MORE: email triage (wi_super_root/agent/triage)
was removed on 2026-11-19. The model stays only until a migration drops the
table. It held one row per received email the triage step had looked at:
what the user should do about it (ignore / notify / respond), and whether
it was urgent.

Ids and the decision only - never the email's text, sender or subject
(email content lives only in the 1h Kafka event; see
docs/security/GMAIL_DATA_HANDLING.md). Anything shown to the user later is
re-read live from Gmail by message_id. Rows older than RETENTION_DAYS are
deleted as new ones arrive; account deletion removes the rest (FK cascade).
"""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin

RETENTION_DAYS = 14


class TriageDecision:
    IGNORE = "ignore"     # nothing for the user to do
    NOTIFY = "notify"     # worth knowing, no reply needed
    RESPOND = "respond"   # the user should reply

    ALL = (IGNORE, NOTIFY, RESPOND)


class EmailTriage(Base, TimestampMixin):
    __tablename__ = "email_triage"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # IngestionDocument.source_id of the email - one decision per email.
    source_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    message_id: Mapped[str] = mapped_column(String(64), nullable=False)
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    urgent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    model: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, default="")

    __table_args__ = (
        UniqueConstraint("user_id", "source_id", name="uq_email_triage_user_source"),
        Index("ix_email_triage_user_received", "user_id", "received_at"),
    )
