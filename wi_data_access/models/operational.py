"""Operational/audit records: sync job runs, OAuth lifecycle events, and
WhatsApp query attempts.

None of these are source data or graph data - they're what makes the
system's own behavior durable and auditable: SyncJob is the queryable
record of one sync attempt (see wi_ingestion's SyncRunner), OAuthEvent is
the audit trail for connect/reauth/disconnect, QueryEvent is the record of
one WhatsApp question-and-answer attempt (see wi_super_root.agent.pipeline's
_answer_via_agent) - which step it got to, how long it took, and why it
failed, for the internal monitoring dashboard in wi_web_service.
"""
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text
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
    # Set by wi_ingestion's POST /sync/cancel/{user_id} on a RUNNING row;
    # SyncRunner.sync_connector polls this between items and, once seen,
    # stops pulling new ones (already-dispatched items still finish) and
    # finalizes status as CANCELLED instead of COMPLETED/FAILED - see
    # sync/runner.py. Never set on a non-RUNNING row.
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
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


class QueryEvent(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "query_events"

    # Nullable - a message from an unlinked phone number never resolves to
    # a User row, but is still worth recording (someone tried to use Wi and
    # couldn't).
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    phone_number: Mapped[str] = mapped_column(String(20), nullable=False)
    question_preview: Mapped[str] = mapped_column(String(200), nullable=False)
    # "SUCCESS" / "NOT_LINKED" / "FAILED" - see wi_super_root.agent.pipeline._answer_via_agent.
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    duration_ms: Mapped[Optional[int]] = mapped_column(nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_query_events_user_id", "user_id"),
        Index("ix_query_events_status", "status"),
        Index("ix_query_events_created_at", "created_at"),
    )


class IngestionItemEvent(Base, UUIDMixin, TimestampMixin):
    """One row per individual item (one email, one calendar event, ...)
    processed within a SyncJob - SyncJob itself only has an aggregate
    records_processed count, not which items or what happened to each one.
    Written by wi_ingestion's SyncRunner.sync_connector, one row right
    after each process_and_ingest call succeeds or raises, so the
    dashboard's connector drill-down can show real item-level history
    ("this specific email failed, here's why") instead of only a per-run
    aggregate.
    """
    __tablename__ = "ingestion_item_events"

    sync_job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sync_jobs.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    connector_type: Mapped[str] = mapped_column(String(50), nullable=False)
    # A human-readable label for the item ("Email: ...", "Calendar Event:
    # ..." - see processors/gmail.py and processors/calendar.py's generic
    # `title` field), not the item's own database id - this is a read-only
    # audit trail, not something joined back to gmail_messages/calendar_events.
    item_title: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    duration_ms: Mapped[Optional[int]] = mapped_column(nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_ingestion_item_events_sync_job_id", "sync_job_id"),
        Index("ix_ingestion_item_events_user_id", "user_id"),
        Index("ix_ingestion_item_events_created_at", "created_at"),
    )


class WhatsAppLinkCode(Base, UUIDMixin, TimestampMixin):
    """A short-lived, single-use code shown during demo.getwi.app signup's
    "Connect your WhatsApp" step (see wi_web_service/api/whatsapp_link.py)
    - the user sends it to Wi's WhatsApp number, and wi_super_root's Meta
    webhook (meta_webhook.py's _consume_whatsapp_link_code) consumes it on
    the matching inbound message, since that's the only way to get a
    visitor's real WhatsApp display name (the Cloud API only reveals it on
    an incoming message - it's never available from the phone number
    alone). Distinct from User.invite_code (that one is permanent and
    reusable); this one is single-use and expires.
    """
    __tablename__ = "whatsapp_link_codes"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(12), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    whatsapp_display_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)

    __table_args__ = (
        Index("ix_whatsapp_link_codes_user_id", "user_id"),
        Index("ix_whatsapp_link_codes_code", "code"),
    )


class WhatsAppConnectToken(Base, UUIDMixin, TimestampMixin):
    """Single-use, short-lived token minted by wi_super_root (either the
    onboarding conversation's start_google_connect tool, or a later
    "you haven't connected Google yet" prompt - see
    wi_super_root/agent/connect_link.py) and sent to the user as a
    clickable link. wi_web_service's GET /connect/whatsapp/{token}
    consumes it, issues a real session cookie for that user_id (no OTP -
    Meta already proved phone ownership by delivering their WhatsApp
    message), and redirects straight into the existing Google OAuth
    consent flow.

    Deliberately NOT WhatsAppLinkCode, despite the similar shape: that
    one is demo-only, INBOUND (a user types a code INTO WhatsApp), and
    identifies a display name for an ALREADY-authenticated user. This is
    real-traffic, OUTBOUND (a user clicks a link sent FROM WhatsApp), has
    no demo gating, and identifies nothing - it only authorizes a
    session for an already-known user_id.
    """
    __tablename__ = "whatsapp_connect_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # secrets.token_urlsafe(32) - long enough that WhatsAppLinkCode's
    # retry-on-collision loop (needed for its short 8-hex code) isn't
    # necessary here.
    token: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_whatsapp_connect_tokens_user_id", "user_id"),
        Index("ix_whatsapp_connect_tokens_token", "token"),
    )


class EndpointCheckEvent(Base, UUIDMixin, TimestampMixin):
    """One row per live endpoint check the internal dashboard makes (see
    wi_web_service/api/internal.py's _SAFE_TO_CALL) - lets the dashboard show
    a real history of past requests to an endpoint, not just its current
    live status.
    """
    __tablename__ = "endpoint_check_events"

    service_name: Mapped[str] = mapped_column(String(50), nullable=False)
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    path: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    http_status: Mapped[Optional[int]] = mapped_column(nullable=True)
    latency_ms: Mapped[Optional[int]] = mapped_column(nullable=True)
    detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_endpoint_check_events_lookup", "service_name", "method", "path", "created_at"),
    )
