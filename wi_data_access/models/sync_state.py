"""Incremental-sync checkpoint for every connector type, in one table.

One row per (connection, connector_type, resource_key) - e.g. a Gmail
mailbox, or one specific calendar. Deliberately connector-agnostic: every
provider's resume point (Gmail historyId, Calendar syncToken, a future
connector's page/delta token) is just an opaque `sync_token` string here,
so adding a new connector needs no new table or migration - only a new
connector_type value. Anything a connector needs beyond the shared columns
goes in `extra` rather than a new column.

Separate from SyncJob (operational.py): a checkpoint is "where to resume
from," a SyncJob is "what happened on one attempt."
"""
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, UUIDMixin, TimestampMixin


class ConnectorSyncState(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "connector_sync_state"

    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("google_connections.id", ondelete="CASCADE"), nullable=False
    )
    connector_type: Mapped[str] = mapped_column(String(50), nullable=False)  # "gmail" | "calendar" | ...
    # Which sub-resource of the connector this checkpoint covers, for
    # connectors that sync several independently (Calendar: one row per
    # calendar id). "" for connectors with a single stream per connection
    # (Gmail) - an empty string rather than NULL so the unique constraint
    # below still holds.
    resource_key: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)
    resource_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    sync_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sync_status: Mapped[str] = mapped_column(String(30), default="INITIAL_SYNC", nullable=False)
    # Push-notification subscription (Gmail watch, Calendar channel), if any.
    channel_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    channel_resource_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    channel_expiration_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_full_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_incremental_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_successful_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    last_error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    extra: Mapped[dict] = mapped_column(default=dict, server_default=text("'{}'::jsonb"), nullable=False)

    __table_args__ = (
        UniqueConstraint("connection_id", "connector_type", "resource_key", name="uq_connector_sync_state"),
        Index("ix_connector_sync_state_sync_status", "sync_status"),
    )
