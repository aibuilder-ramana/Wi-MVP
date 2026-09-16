"""Gmail source data: threads, messages, and the incremental-sync checkpoint."""
import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, UUIDMixin, TimestampMixin


class GmailThread(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "gmail_threads"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("google_connections.id", ondelete="CASCADE"), nullable=False
    )
    google_thread_id: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_message_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    message_count: Mapped[int] = mapped_column(default=0, nullable=False)
    snippet: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    labels: Mapped[List[str]] = mapped_column(ARRAY(String), default=list, nullable=False)

    __table_args__ = (
        UniqueConstraint("connection_id", "google_thread_id", name="uq_connection_thread"),
        Index("ix_gmail_threads_user_id", "user_id"),
        Index("ix_gmail_threads_connection_id", "connection_id"),
        Index("ix_gmail_threads_last_message_at", "last_message_at"),
    )


class GmailMessage(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "gmail_messages"

    thread_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gmail_threads.id", ondelete="CASCADE"), nullable=False
    )
    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("google_connections.id", ondelete="CASCADE"), nullable=False
    )
    google_message_id: Mapped[str] = mapped_column(String(255), nullable=False)
    google_history_id: Mapped[str] = mapped_column(String(100), nullable=False)
    sender_email: Mapped[str] = mapped_column(String(320), nullable=False)
    sender_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    recipients: Mapped[list] = mapped_column(default=list, nullable=False)
    cc: Mapped[list] = mapped_column(default=list, nullable=False)
    bcc: Mapped[list] = mapped_column(default=list, nullable=False)
    subject: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    internal_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    labels: Mapped[List[str]] = mapped_column(ARRAY(String), default=list, nullable=False)
    is_deleted: Mapped[bool] = mapped_column(default=False, nullable=False)

    __table_args__ = (
        UniqueConstraint("connection_id", "google_message_id", name="uq_connection_message"),
        Index("ix_gmail_messages_thread_id", "thread_id"),
        Index("ix_gmail_messages_connection_id", "connection_id"),
        Index("ix_gmail_messages_internal_date", "internal_date"),
    )


class GmailSyncState(Base):
    __tablename__ = "gmail_sync_state"

    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("google_connections.id", ondelete="CASCADE"), primary_key=True
    )
    history_id: Mapped[str] = mapped_column(String(100), nullable=False)
    watch_expiration_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_full_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_incremental_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_successful_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    sync_status: Mapped[str] = mapped_column(default="INITIAL_SYNC", nullable=False)
    last_error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    last_error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
