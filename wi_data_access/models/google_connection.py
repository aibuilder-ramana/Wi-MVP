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
    # Historical - set once, at creation, when wi_web_service cloned the
    # shared demo Google identity onto a new user (api/workspace.py's
    # _clone_demo_connection, deleted 2026-11-02 along with demo.getwi.app's
    # whole cloning mechanism). Nothing sets this True anymore; "demo"
    # treatment for an account is now purely a phone-allowlist check (see
    # wi_web_service/circle/demo.py and wi_data_access/config's
    # FeatureFlags.demo_phone_allowlist), independent of which Google
    # account is connected. Column kept rather than migrated away, since
    # existing rows still carry real historical data.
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
