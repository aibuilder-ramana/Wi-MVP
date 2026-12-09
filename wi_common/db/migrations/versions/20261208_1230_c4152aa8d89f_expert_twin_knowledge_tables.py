"""expert twin knowledge tables

Revision ID: c4152aa8d89f
Revises: b3f7c1a9d2e6
Create Date: 2026-12-08 12:30:56.608838

Only the eight tables the expert's twin training owns (X02), reviewed by hand.
The autogenerate also saw unrelated local drift (LangGraph checkpoints, old
server defaults); none of that belongs in this migration.
"""
from typing import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c4152aa8d89f"
down_revision: str | None = "b3f7c1a9d2e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "twin_sources",
        sa.Column("expert_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("role", sa.String(length=10), nullable=False),
        sa.Column("url", sa.String(length=2048), nullable=True),
        sa.Column("title", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("error", sa.String(length=50), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('profile', 'link', 'file', 'video')", name="ck_twin_sources_kind",
        ),
        sa.CheckConstraint("role IN ('own', 'reference')", name="ck_twin_sources_role"),
        sa.CheckConstraint(
            "status IN ('reading', 'review', 'active', 'failed', 'removed')",
            name="ck_twin_sources_status",
        ),
        sa.ForeignKeyConstraint(["expert_id"], ["experts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "twin_profile_card",
        sa.Column("expert_id", sa.UUID(), nullable=False),
        sa.Column("text", sa.String(length=2500), nullable=False),
        sa.Column("inputs_hash", sa.String(length=64), nullable=False),
        sa.Column("built_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["expert_id"], ["experts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("expert_id"),
    )
    op.create_table(
        "twin_question_sets",
        sa.Column("expert_id", sa.UUID(), nullable=False),
        sa.Column("questions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["expert_id"], ["experts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("expert_id"),
    )
    op.create_table(
        "twin_learned",
        sa.Column("source_id", sa.UUID(), nullable=False),
        sa.Column("text", sa.String(length=400), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint("status IN ('pending', 'kept', 'dropped')", name="ck_twin_learned_status"),
        sa.ForeignKeyConstraint(["source_id"], ["twin_sources.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "twin_chunks",
        sa.Column("source_id", sa.UUID(), nullable=False),
        sa.Column("expert_id", sa.UUID(), nullable=False),
        sa.Column("text", sa.String(length=1500), nullable=False),
        sa.Column("embedding", Vector(1536), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["expert_id"], ["experts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_id"], ["twin_sources.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_twin_chunks_embedding_hnsw", "twin_chunks", ["embedding"], unique=False,
        postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_index("ix_twin_chunks_expert_id", "twin_chunks", ["expert_id"], unique=False)
    op.create_table(
        "twin_examples",
        sa.Column("expert_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=True),
        sa.Column("stars", sa.SmallInteger(), nullable=True),
        sa.Column("origin", sa.String(length=20), nullable=False),
        sa.Column("request_key", sa.String(length=128), nullable=True),
        sa.Column("chat_message_id", sa.UUID(), nullable=True),
        sa.Column("embedding", Vector(1536), nullable=True),
        sa.Column("in_test_set", sa.Boolean(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('picked', 'approved', 'corrected')", name="ck_twin_examples_kind"),
        sa.CheckConstraint(
            "origin IN ('train_pick', 'train_challenge', 'chat_correct')",
            name="ck_twin_examples_origin",
        ),
        sa.CheckConstraint("stars IS NULL OR stars BETWEEN 1 AND 5", name="ck_twin_examples_stars"),
        sa.ForeignKeyConstraint(["chat_message_id"], ["expert_chat_messages.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["expert_id"], ["experts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_twin_examples_embedding_hnsw", "twin_examples", ["embedding"], unique=False,
        postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_index("ix_twin_examples_expert_kind", "twin_examples", ["expert_id", "kind"], unique=False)
    op.create_index(
        "uq_twin_examples_expert_request_key", "twin_examples", ["expert_id", "request_key"],
        unique=True, postgresql_where=sa.text("request_key IS NOT NULL"),
    )
    op.create_table(
        "twin_rules",
        sa.Column("expert_id", sa.UUID(), nullable=False),
        sa.Column("text", sa.String(length=300), nullable=False),
        sa.Column("origin", sa.String(length=20), nullable=False),
        sa.Column("example_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("origin IN ('manual', 'from_correction')", name="ck_twin_rules_origin"),
        sa.ForeignKeyConstraint(["example_id"], ["twin_examples.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["expert_id"], ["experts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "twin_test_runs",
        sa.Column("expert_id", sa.UUID(), nullable=False),
        sa.Column("example_id", sa.UUID(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("verdict", sa.String(length=10), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("ran_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint(
            "status IN ('running', 'done', 'failed')", name="ck_twin_test_runs_status",
        ),
        sa.CheckConstraint(
            "verdict IN ('same', 'drifted', 'unknown') OR verdict IS NULL",
            name="ck_twin_test_runs_verdict",
        ),
        sa.ForeignKeyConstraint(["example_id"], ["twin_examples.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["expert_id"], ["experts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("twin_test_runs")
    op.drop_table("twin_rules")
    op.drop_index(
        "uq_twin_examples_expert_request_key", table_name="twin_examples",
        postgresql_where=sa.text("request_key IS NOT NULL"),
    )
    op.drop_index("ix_twin_examples_expert_kind", table_name="twin_examples")
    op.drop_index(
        "ix_twin_examples_embedding_hnsw", table_name="twin_examples",
        postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.drop_table("twin_examples")
    op.drop_index("ix_twin_chunks_expert_id", table_name="twin_chunks")
    op.drop_index(
        "ix_twin_chunks_embedding_hnsw", table_name="twin_chunks",
        postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.drop_table("twin_chunks")
    op.drop_table("twin_learned")
    op.drop_table("twin_question_sets")
    op.drop_table("twin_profile_card")
    op.drop_table("twin_sources")
