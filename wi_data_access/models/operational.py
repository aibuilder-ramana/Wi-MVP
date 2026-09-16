"""Operational/audit records: sync job runs and OAuth lifecycle events.

Neither is source data or graph data - they're what makes sync durable and
auditable: SyncJob is the queryable record of one sync attempt (see
wi_ingestion's SyncRunner), OAuthEvent is the audit trail for connect/
reauth/disconnect.
"""
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, UUIDMixin, TimestampMixin


class SyncJob(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "sync_jobs"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("google_connections.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(default="GOOGLE", nullable=False)
    resource_type: Mapped[str] = mapped_column(String(50), nullable=False)
    sync_type: Mapped[str] = mapped_column(default="INCREMENTAL", nullable=False)
    status: Mapped[str] = mapped_column(default="QUEUED", nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    records_processed: Mapped[int] = mapped_column(default=0, nullable=False)
    records_created: Mapped[int] = mapped_column(default=0, nullable=False)
    records_updated: Mapped[int] = mapped_column(default=0, nullable=False)
    records_deleted: Mapped[int] = mapped_column(default=0, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_sync_jobs_user_id", "user_id"),
        Index("ix_sync_jobs_connection_id", "connection_id"),
        Index("ix_sync_jobs_status", "status"),
        Index("ix_sync_jobs_created_at", "created_at"),
    )


class OAuthEvent(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "oauth_events"

    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    connection_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("google_connections.id", ondelete="SET NULL"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_oauth_events_user_id", "user_id"),
        Index("ix_oauth_events_connection_id", "connection_id"),
        Index("ix_oauth_events_event_type", "event_type"),
        Index("ix_oauth_events_created_at", "created_at"),
    )
