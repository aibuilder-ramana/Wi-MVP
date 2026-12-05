"""The outbox between wi_connectors and Kafka.

wi_connectors writes one row here, in the same transaction as the item's
IngestionDocument, carrying the item's content. The outbox relay
(wi_common.events.log) publishes rows to the ingestion-events topic in id
order and deletes each one once Kafka has acknowledged it, so the table
only ever holds events not yet confirmed sent. Consumers (wi_nudges,
wi_personfinder, wi_rag) read Kafka, never this table.

IngestionEvent.id is a plain autoincrement bigint, not this codebase's
usual UUID primary key (see base.UUIDMixin) - deliberately, since the
relay publishes in id order and needs a single, stable total order. A UUID4 primary key has no such order;
ordering by created_at instead is exactly the kind of thing that silently
drops a row under concurrent commits (a later-committing transaction can
get an earlier timestamp). A bigint identity column, assigned in commit
order, doesn't have that problem.
"""
import uuid
from datetime import datetime
from typing import Any, Optional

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
    cleaned email text and its sender/recipients/subject/labels). The row is
    deleted as soon as Kafka has acknowledged it - consumers read the item
    from the Kafka message, so no email content stays in Postgres.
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
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    event_metadata: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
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
