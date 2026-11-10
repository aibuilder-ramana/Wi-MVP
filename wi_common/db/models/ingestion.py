"""The canonical, source-agnostic document that feeds the knowledge graph."""
import uuid
from typing import Optional

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin


class IngestionDocument(Base, TimestampMixin):
    """Normalized, dedupable content extracted from a source item.

    The row is an identity and dedup record, not a copy of the item: for
    Gmail it holds only ids (message/thread/connection), the receive time
    and content_hash. The email text and its sender/recipients/subject
    travel only inside the ingestion event on Kafka (see IngestionEvent),
    so nothing here can be read back as email content.
    `graphiti_episode_uuid` links back to the episode Graphiti created from
    it, for traceability without duplicating graph storage in Postgres.
    """

    __tablename__ = "ingestion_documents"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    # Legacy only: new Gmail documents have no stored content (the text
    # travels inside the Kafka event), so this is NULL for them.
    content_location: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    doc_metadata: Mapped[dict] = mapped_column(default=dict, nullable=False)
    version: Mapped[int] = mapped_column(default=1, nullable=False)
    graphiti_episode_uuid: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)

    __table_args__ = (
        UniqueConstraint("source_type", "source_id", name="uq_source_type_id"),
        Index("ix_ingestion_documents_user_id", "user_id"),
        Index("ix_ingestion_documents_source_type", "source_type"),
        Index("ix_ingestion_documents_content_hash", "content_hash"),
    )
