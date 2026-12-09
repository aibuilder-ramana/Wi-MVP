"""The knowledge an expert teaches their own twin (D24/D25).

    experts ──< twin_sources ──< twin_learned
                   └──< twin_chunks
    experts ──< twin_examples ──< twin_rules (the rule can outlive the example)
    experts ──1:1── twin_profile_card
    experts ──< twin_test_runs
    experts ──1:1── twin_question_sets

Everything hangs off experts.id with ON DELETE CASCADE: the expert's knowledge
is theirs (D25), and deleting the expert deletes all of it. Nothing here is
shared between experts or used for anything else. Embeddings are 1536-dim
(text-embedding-3-small); a correction is stored even when its embedding is
missing (nullable), so the model can still use the answer and recompute later.
"""
import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    func,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin
from .expert import _one_of

EMBEDDING_DIM = 1536
SOURCE_KINDS = ("profile", "link", "file", "video")
SOURCE_ROLES = ("own", "reference")
SOURCE_STATUSES = ("reading", "review", "active", "failed", "removed")
LEARNED_STATUSES = ("pending", "kept", "dropped")
EXAMPLE_KINDS = ("picked", "approved", "corrected")
EXAMPLE_ORIGINS = ("train_pick", "train_challenge", "chat_correct")
RULE_ORIGINS = ("manual", "from_correction")
TEST_VERDICTS = ("same", "drifted", "unknown")
TEST_STATUSES = ("running", "done", "failed")


class TwinSource(Base, UUIDMixin, TimestampMixin):
    """A source the expert gave the twin: their profile, a link, a file or a video."""
    __tablename__ = "twin_sources"

    expert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experts.id", ondelete="CASCADE"), nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    role: Mapped[str] = mapped_column(String(10), default="own", nullable=False)
    url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="reading", nullable=False)
    # A code ("interrupted", "unsupported", ...), never the content or the full URL.
    error: Mapped[str | None] = mapped_column(String(50), nullable=True)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        CheckConstraint(_one_of("kind", SOURCE_KINDS), name="ck_twin_sources_kind"),
        CheckConstraint(_one_of("role", SOURCE_ROLES), name="ck_twin_sources_role"),
        CheckConstraint(_one_of("status", SOURCE_STATUSES), name="ck_twin_sources_status"),
    )


class TwinLearned(Base, UUIDMixin):
    """One point Wi learned from a source, waiting for the expert to keep it or drop it."""
    __tablename__ = "twin_learned"

    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("twin_sources.id", ondelete="CASCADE"), nullable=False,
    )
    text: Mapped[str] = mapped_column(String(400), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="pending", nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    __table_args__ = (
        CheckConstraint(_one_of("status", LEARNED_STATUSES), name="ck_twin_learned_status"),
    )


class TwinChunk(Base, UUIDMixin):
    """A piece of a source's text, with its embedding, for retrieval."""
    __tablename__ = "twin_chunks"

    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("twin_sources.id", ondelete="CASCADE"), nullable=False,
    )
    # Denormalized for the per-expert filter and the b-tree index.
    expert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experts.id", ondelete="CASCADE"), nullable=False,
    )
    text: Mapped[str] = mapped_column(String(1500), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    __table_args__ = (Index("ix_twin_chunks_expert_id", "expert_id"),)


Index(
    "ix_twin_chunks_embedding_hnsw", TwinChunk.embedding,
    postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"},
)


class TwinExample(Base, UUIDMixin, TimestampMixin):
    """An answer the expert picked, approved or corrected; the twin's teaching."""
    __tablename__ = "twin_examples"

    expert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experts.id", ondelete="CASCADE"), nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    stars: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    origin: Mapped[str] = mapped_column(String(20), nullable=False)
    # The question_id of the set (pick) or the front's client_id (challenge,
    # verdict, correct): a retried request returns the same example.
    request_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    chat_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("expert_chat_messages.id", ondelete="SET NULL"), nullable=True,
    )
    # Nullable: a correction must survive an embedding failure (D25).
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    in_test_set: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        CheckConstraint(_one_of("kind", EXAMPLE_KINDS), name="ck_twin_examples_kind"),
        CheckConstraint(_one_of("origin", EXAMPLE_ORIGINS), name="ck_twin_examples_origin"),
        CheckConstraint("stars IS NULL OR stars BETWEEN 1 AND 5", name="ck_twin_examples_stars"),
        Index("ix_twin_examples_expert_kind", "expert_id", "kind"),
    )


Index(
    "ix_twin_examples_embedding_hnsw", TwinExample.embedding,
    postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"},
)
# Partial: examples without an embedding (a failed one) never collide, and the
# same pick/client_id can't be saved twice.
Index(
    "uq_twin_examples_expert_request_key", TwinExample.expert_id, TwinExample.request_key,
    unique=True, postgresql_where=sql_text("request_key IS NOT NULL"),
)


class TwinRule(Base, UUIDMixin, TimestampMixin):
    """A rule in the expert's own words, or the general rule confirmed after a correction."""
    __tablename__ = "twin_rules"

    expert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experts.id", ondelete="CASCADE"), nullable=False,
    )
    text: Mapped[str] = mapped_column(String(300), nullable=False)
    origin: Mapped[str] = mapped_column(String(20), nullable=False)
    # The example the rule came from; the rule stays if that example is deleted.
    example_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("twin_examples.id", ondelete="SET NULL"), nullable=True,
    )

    __table_args__ = (
        CheckConstraint(_one_of("origin", RULE_ORIGINS), name="ck_twin_rules_origin"),
    )


class TwinProfileCard(Base):
    """The short, always-present summary of the expert; rebuilt when its inputs change."""
    __tablename__ = "twin_profile_card"

    expert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experts.id", ondelete="CASCADE"), primary_key=True,
    )
    text: Mapped[str] = mapped_column(String(2500), nullable=False)
    inputs_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    built_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now(), nullable=False)


class TwinTestRun(Base, UUIDMixin):
    """One run of the fixed test set, after a change to sources or rules."""
    __tablename__ = "twin_test_runs"

    expert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experts.id", ondelete="CASCADE"), nullable=False,
    )
    example_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("twin_examples.id", ondelete="CASCADE"), nullable=False,
    )
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "unknown" (the judge failed or hesitated) never counts as a regression.
    verdict: Mapped[str | None] = mapped_column(String(10), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="running", nullable=False)
    ran_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(_one_of("verdict", TEST_VERDICTS) + " OR verdict IS NULL",
                        name="ck_twin_test_runs_verdict"),
        CheckConstraint(_one_of("status", TEST_STATUSES), name="ck_twin_test_runs_status"),
    )


class TwinQuestionSet(Base):
    """The four questions currently shown in the training quadrant (30 min max)."""
    __tablename__ = "twin_question_sets"

    expert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experts.id", ondelete="CASCADE"), primary_key=True,
    )
    questions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now(), nullable=False)
