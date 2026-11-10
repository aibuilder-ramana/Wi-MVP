"""The producer/consumer event log between wi_connectors and its consumers
(wi_nudges, wi_personfinder, wi_rag, and whatever reads this later).

wi_connectors is a pure producer: fetch from Gmail/Calendar, write the
content to cold storage (wi_common.storage), write one row here.
Everything downstream - indexing, candidate signals, nudge triggers - is
a consumer, reading this table instead of Gmail/Calendar/IngestionDocument
directly, each advancing its own cursor independently so one consumer
being slow, broken, or turned off never blocks another.

IngestionEvent.id is a plain autoincrement bigint, not this codebase's
usual UUID primary key (see base.UUIDMixin) - deliberately, since this
table only works as an append-only log if "everything after X" has a
single, stable total order. A UUID4 primary key has no such order;
ordering by created_at instead is exactly the kind of thing that silently
drops a row under concurrent commits (a later-committing transaction can
get an earlier timestamp). A bigint identity column, assigned in commit
order, doesn't have that problem.
"""
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class IngestionEvent(Base):
    """One row per newly-created-or-changed IngestionDocument - see
    wi_connectors/sync/steps.py's RecordIngestionDocument, the only writer.
    Immutable once written (no updated_at): a content change is a new row,
    never an edit to an old one, so a consumer part-way through reading
    never sees a row change under it.

    content and event_metadata carry the item itself (for Gmail: the
    cleaned email text and its sender/recipients/subject/labels). They exist
    only until the outbox relay has published the row to Kafka, which then
    sets both to NULL - consumers read them from the Kafka message, so no
    email content stays in Postgres. content_location is only set for
    legacy rows whose content was in cold storage.
    """

    __tablename__ = "ingestion_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # Same SourceType values IngestionDocument.source_type uses (GMAIL_MESSAGE,
    # CALENDAR_EVENT, ...) - a plain str, not a native Postgres enum, so a
    # new source type never needs an enum-type migration.
    source_type: Mapped[str] = mapped_column(nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    content_location: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    content: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    event_metadata: Mapped[Optional[dict]] = mapped_column(nullable=True)
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), nullable=False
    )

    __table_args__ = (
        # Defends against emitting a second event for content that didn't
        # actually change (e.g. RecordIngestionDocument's step is retried
        # after a crash) - ON CONFLICT DO NOTHING at insert time, see
        # wi_common.events.log.emit_event.
        UniqueConstraint(
            "source_type", "source_id", "content_hash", name="uq_ingestion_event_source_hash"
        ),
        Index("ix_ingestion_events_user_id", "user_id"),
        Index("ix_ingestion_events_source_type", "source_type"),
    )


class IngestionEventCursor(Base):
    """How far each consumer (by name - "wi_nudges", "wi_personfinder",
    "wi_rag", ...) has gotten through IngestionEvent's id sequence.
    Turning a consumer off and back on later (see the per-consumer feature
    flags in wi_common.config) just pauses this row - it resumes
    from exactly where it left off, nothing is replayed or skipped.
    """

    __tablename__ = "ingestion_event_cursors"

    consumer_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_processed_event_id: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False
    )


class IngestionEventFailure(Base):
    """Per-(consumer, event) retry bookkeeping - lets a consumer retry a
    genuinely failing event a bounded number of times (its cursor isn't
    advanced past it yet) before giving up and skipping it (dead-letter by
    advancing past it anyway) rather than one poison event blocking that
    consumer forever. See wi_common.events.log.run_consumer_loop.
    """

    __tablename__ = "ingestion_event_failures"

    consumer_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ingestion_events.id", ondelete="CASCADE"), primary_key=True
    )
    attempt_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False
    )
