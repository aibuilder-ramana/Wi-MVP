"""Calendar source data: events and the incremental-sync checkpoint."""
import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, UUIDMixin, TimestampMixin


class CalendarSyncState(Base):
    __tablename__ = "calendar_sync_state"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("google_connections.id", ondelete="CASCADE"), nullable=False
    )
    calendar_id: Mapped[str] = mapped_column(String(255), nullable=False)
    calendar_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    sync_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    channel_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    resource_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    channel_expiration_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_full_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_incremental_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_successful_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    sync_status: Mapped[str] = mapped_column(default="INITIAL_SYNC", nullable=False)
    last_error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    last_error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("connection_id", "calendar_id", name="uq_connection_calendar"),
        Index("ix_calendar_sync_state_connection_id", "connection_id"),
        Index("ix_calendar_sync_state_status", "sync_status"),
    )


class CalendarEvent(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "calendar_events"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("google_connections.id", ondelete="CASCADE"), nullable=False
    )
    calendar_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    google_event_id: Mapped[str] = mapped_column(String(512), nullable=False)
    google_etag: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(default="CONFIRMED", nullable=False)
    title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    location: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timezone: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    is_all_day: Mapped[bool] = mapped_column(default=False, nullable=False)
    organizer_email: Mapped[Optional[str]] = mapped_column(String(320), nullable=True)
    html_link: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    recurrence: Mapped[Optional[List[str]]] = mapped_column(ARRAY(String), nullable=True)
    attendees: Mapped[Optional[List[dict]]] = mapped_column(JSONB, nullable=True)
    google_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("connection_id", "calendar_id", "google_event_id", name="uq_connection_calendar_event"),
        Index("ix_calendar_events_connection_id", "connection_id"),
        Index("ix_calendar_events_start_time", "start_time"),
        Index("ix_calendar_events_user_id", "user_id"),
    )
