"""Operational/audit records: sync job runs and WhatsApp query attempts.

None of these are source data or graph data - they're what makes the
system's own behavior durable and auditable: SyncJob is the queryable
record of one sync attempt (see wi_connectors's SyncRunner), QueryEvent is
the record of one WhatsApp question-and-answer attempt (see
wi_super_root.agent.pipeline's _answer_via_agent) - which step it got to,
how long it took, and why it failed, for the internal monitoring
dashboard in wi_web_service.
"""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin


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
    # Set by wi_connectors's POST /sync/cancel/{user_id} on a RUNNING row;
    # SyncRunner.sync_connector polls this between items and, once seen,
    # stops pulling new ones (already-dispatched items still finish) and
    # finalizes status as CANCELLED instead of COMPLETED/FAILED - see
    # sync/runner.py. Never set on a non-RUNNING row.
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    records_processed: Mapped[int] = mapped_column(default=0, nullable=False)
    records_created: Mapped[int] = mapped_column(default=0, nullable=False)
    records_updated: Mapped[int] = mapped_column(default=0, nullable=False)
    records_deleted: Mapped[int] = mapped_column(default=0, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_sync_jobs_user_id", "user_id"),
        Index("ix_sync_jobs_connection_id", "connection_id"),
        Index("ix_sync_jobs_status", "status"),
        Index("ix_sync_jobs_created_at", "created_at"),
    )


class QueryEvent(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "query_events"

    # Nullable - a message from an unlinked phone number never resolves to
    # a User row, but is still worth recording (someone tried to use Wi and
    # couldn't).
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    phone_number: Mapped[str] = mapped_column(String(20), nullable=False)
    question_preview: Mapped[str] = mapped_column(String(200), nullable=False)
    # "SUCCESS" / "NOT_LINKED" / "FAILED" - see wi_super_root.agent.pipeline._answer_via_agent.
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_query_events_user_id", "user_id"),
        Index("ix_query_events_status", "status"),
        Index("ix_query_events_created_at", "created_at"),
    )


class IngestionItemEvent(Base, UUIDMixin, TimestampMixin):
    """One row per individual item (one email, one calendar event, ...)
    processed within a SyncJob - SyncJob itself only has an aggregate
    records_processed count, not which items or what happened to each one.
    Written by wi_connectors's SyncRunner.sync_connector, one row right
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
    item_title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_ingestion_item_events_sync_job_id", "sync_job_id"),
        Index("ix_ingestion_item_events_user_id", "user_id"),
        Index("ix_ingestion_item_events_created_at", "created_at"),
    )


class ExpertRecommendation(Base, TimestampMixin):
    """One Wi Expert card sent on WhatsApp (demo). The card's "See their
    answer" link is /expert/{token} on wi-web-service, which reads this row
    to show the expert, why they were recommended and their digital twin's
    answer to the question, and records the mock payment that unlocks
    talking to them.

    token is the primary key and the only thing in the link: 22 random
    url-safe characters, so the page needs no sign-in (it is opened from
    WhatsApp) and cannot be guessed. Rows expire after 24 hours and are
    removed with the user (FK cascade).
    """
    __tablename__ = "expert_recommendations"

    token: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expert_id: Mapped[str] = mapped_column(String(64), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LLMDailySpend(Base):
    """Estimated LLM/embedding spend per UTC day, across every service.
    Written and read by llm_gateway/budget.py (raw SQL, so the gateway
    doesn't depend on these models), which refuses new calls once today's
    total reaches LLM_DAILY_BUDGET_USD."""
    __tablename__ = "llm_daily_spend"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False, default=0)
    calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LLMUsageDaily(Base):
    """LLM/embedding usage per UTC day, user, feature and model - the
    per-user breakdown behind llm_daily_spend's total. Written by
    llm_gateway/budget.py in the same statement as llm_daily_spend (raw
    SQL), read by Grafana. user_id is NULL for work no user triggered;
    the unique index treats NULLs as equal so those rows aggregate too.
    Rows go with the user on account deletion (ON DELETE CASCADE)."""
    __tablename__ = "llm_usage"
    __table_args__ = (
        Index(
            "uq_llm_usage_day_user_feature_model", "day", "user_id", "feature", "model",
            unique=True, postgresql_nulls_not_distinct=True,
        ),
        Index("ix_llm_usage_user_id_day", "user_id", "day"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    feature: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
