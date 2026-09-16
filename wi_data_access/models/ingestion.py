"""The canonical, source-agnostic document that feeds the knowledge graph."""
import uuid
from typing import Optional

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin


class IngestionDocument(Base, TimestampMixin):
    """Normalized, dedupable content extracted from a source item.

    This is what actually feeds the knowledge graph: the text at
    `content_location` (in cold storage - see wi_data_access.storage) is
    handed to GraphService.add_episode() as-is (no separate chunking/
    embedding table - Graphiti does its own extraction and embedding in
    Neo4j). Postgres never holds the content itself, only content_hash
    (cheap dedup without a storage round-trip) and the pointer to it -
    search never reads this row or its content, only Neo4j, so this is a
    write-once, rarely-read archive purely for re-processing.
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
    content_location: Mapped[str] = mapped_column(String(512), nullable=False)
    doc_metadata: Mapped[dict] = mapped_column(default=dict, nullable=False)
    version: Mapped[int] = mapped_column(default=1, nullable=False)
    graphiti_episode_uuid: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)

    __table_args__ = (
        UniqueConstraint("source_type", "source_id", name="uq_source_type_id"),
        Index("ix_ingestion_documents_user_id", "user_id"),
        Index("ix_ingestion_documents_source_type", "source_type"),
        Index("ix_ingestion_documents_content_hash", "content_hash"),
    )
