"""Code-level topic ledger - the source of truth for category/topic
aggregation questions ("how many people emailed about health", "how many
meetings about travel").

Exists for the same reason financial_transactions does (see
wi_data_access/models/finance.py): direct graph inspection (2026-09)
found Graphiti's LLM entity extraction is genuinely incomplete at
creating Topic nodes - confirmed concretely by two emails whose subject
literally read "Discussion: Recruiting"/"Discussion: Career Coaching"
mentioning ONLY the sender, no Topic entity at all, and by category-count
queries recovering barely a third of the real senders even after fixing
the query layer to use the graph's own (correctly normalized)
Topic.category property. The graph's Topic extraction is real and mostly
works, but "mostly" isn't good enough for an exact count - this table is
populated by a narrow, dedicated LLM call per item (see
wi_ingestion/topics/extractor.py), independent of whatever Graphiti's own
broader extraction happens to notice, the same fix shape that made sender
attribution and financial amounts reliable.
"""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin


class TopicLink(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "topic_links"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("google_connections.id", ondelete="CASCADE"), nullable=False
    )
    # The source item's id (Gmail message id or calendar event id) - one
    # item can have more than one topic, so unlike financial_transactions
    # this is NOT unique alone; (connection_id, raw_item_id, topic) is.
    raw_item_id: Mapped[str] = mapped_column(String(255), nullable=False)
    connector_type: Mapped[str] = mapped_column(String(20), nullable=False)  # "gmail" | "calendar"
    topic: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("connection_id", "raw_item_id", "topic", name="uq_connection_raw_item_topic"),
        Index("ix_topic_links_user_category", "user_id", "category"),
        Index("ix_topic_links_user_topic", "user_id", "topic"),
        Index("ix_topic_links_raw_item", "connection_id", "raw_item_id"),
    )
