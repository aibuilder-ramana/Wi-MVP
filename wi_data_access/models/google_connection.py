"""A user's connected Google account - the credential/authorization boundary.

Deliberately separate from per-product sync state (gmail.py/calendar.py's
*SyncState models): this row is "who granted access and with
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
    # Set once, at creation, when wi_web_service clones the shared demo
    # Google identity onto a new user (see api/workspace.py's
    # connect_demo_google) - computed nowhere else. Lets wi_super_root's
    # query pipeline know "this is a demo account" without depending on
    # wi_web_service's DEMO_GOOGLE_EMAIL config or doing a live string
    # comparison on every request the way workspace.py's own `is_demo`
    # API field already does.
    is_demo: Mapped[bool] = mapped_column(default=False, nullable=False)
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )
    last_token_refresh_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    disconnected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # The running minimum reference_time (internal_date / start_time) ever
    # recorded for this connection, kept up to date by
    # wi_producer/sync/steps.py's RecordIngestionDocument. Exists so
    # wi_answer_query's CheckDataCompleteness step (and wi_demo's copy)
    # can answer "how far back does this user's data go" in O(1) without
    # a live MIN() scan over per-item source rows - there are no such rows
    # any more (gmail_messages/calendar_events were dropped once their
    # content moved to IngestionDocument + cold storage).
    earliest_gmail_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    earliest_calendar_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("user_id", "google_subject_id", name="uq_user_google_subject"),
        Index("ix_google_connections_user_id", "user_id"),
        Index("ix_google_connections_google_subject_id", "google_subject_id"),
        Index("ix_google_connections_status", "status"),
    )
