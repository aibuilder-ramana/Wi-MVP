"""A user's connected Google account - the credential/authorization boundary.

Deliberately separate from per-product sync state (gmail.py/calendar.py/
drive.py's *SyncState models): this row is "who granted access and with
what scopes," not "how far has any one product synced."
"""
import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin
from .enums import GoogleConnectionStatus


class GoogleConnection(Base, TimestampMixin):
    """A single Google account connected to a user. A user may have several."""

    __tablename__ = "google_connections"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False
    )
    provider: Mapped[str] = mapped_column(String(30), default="GOOGLE")
    google_subject_id: Mapped[str] = mapped_column(
        String(255), nullable=False
    )
    google_email: Mapped[str] = mapped_column(String(320), nullable=False)
    display_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    encrypted_refresh_token: Mapped[str] = mapped_column(Text, nullable=False)
    granted_scopes: Mapped[List[str]] = mapped_column(
        ARRAY(String), default=list, nullable=False
    )
    status: Mapped[GoogleConnectionStatus] = mapped_column(
        default=GoogleConnectionStatus.ACTIVE, nullable=False
    )
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )
    last_token_refresh_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    disconnected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("user_id", "google_subject_id", name="uq_user_google_subject"),
        Index("ix_google_connections_user_id", "user_id"),
        Index("ix_google_connections_google_subject_id", "google_subject_id"),
        Index("ix_google_connections_status", "status"),
    )
