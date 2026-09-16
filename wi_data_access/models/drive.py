"""Drive source data: files and the incremental-sync checkpoint.

Folders are files with a folder MIME type (file_type=FOLDER) - parent_ids
reconstructs hierarchy, so there's no separate folder table.
"""
import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin


class DriveSyncState(Base):
    __tablename__ = "drive_sync_state"

    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("google_connections.id", ondelete="CASCADE"), primary_key=True
    )
    scope_type: Mapped[str] = mapped_column(default="MY_DRIVE", nullable=False)
    drive_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    start_page_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    page_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    channel_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    resource_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    channel_expiration_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_full_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_incremental_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_successful_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    sync_status: Mapped[str] = mapped_column(default="INITIAL_SYNC", nullable=False)
    last_error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    last_error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class DriveFile(Base, TimestampMixin):
    __tablename__ = "drive_files"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("google_connections.id", ondelete="CASCADE"), nullable=False
    )
    google_file_id: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(default="OTHER", nullable=False)
    parent_ids: Mapped[List[str]] = mapped_column(ARRAY(String), default=list, nullable=False)
    drive_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    owners: Mapped[list] = mapped_column(default=list, nullable=False)
    permissions: Mapped[Optional[List[dict]]] = mapped_column(JSONB, nullable=True)
    web_view_link: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    size_bytes: Mapped[Optional[int]] = mapped_column(nullable=True)
    md5_checksum: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    modified_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    trashed: Mapped[bool] = mapped_column(default=False, nullable=False)
    version: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    head_revision_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_deleted: Mapped[bool] = mapped_column(default=False, nullable=False)
    raw_metadata: Mapped[Optional[dict]] = mapped_column(nullable=True)

    __table_args__ = (
        UniqueConstraint("connection_id", "google_file_id", name="uq_connection_drive_file"),
        Index("ix_drive_files_connection_id", "connection_id"),
        Index("ix_drive_files_user_id", "user_id"),
        Index("ix_drive_files_modified_time", "modified_time"),
        Index("ix_drive_files_is_deleted", "is_deleted"),
    )
