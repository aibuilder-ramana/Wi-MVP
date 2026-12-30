"""Memory step 2 (owner, 2026-12-30): clarification answers and memory extraction jobs.

Adds two tables, drops nothing (docs/agent/MEMORY_STEP2.md):
- clarification_answers: Wi's questions and how the user answered, including "not sure".
- memory_extraction_jobs: one row per user with talk not yet read for memories.

Deploy the code first, then migrate (deploy procedure); the code reads both tables only when
they exist, so the order is safe either way.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e3b7c1d9f4a6"
down_revision = "d8a346b512ec"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "clarification_answers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("topic", sa.String(80), nullable=False),
        sa.Column("request", sa.String(300), nullable=False),
        sa.Column("fact", sa.String(40), nullable=False),
        sa.Column("question", sa.String(200), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("answer", sa.String(300), nullable=True),
        sa.Column("scope", sa.String(8), nullable=False, server_default="task"),
        sa.Column("asked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('answered', 'asked_unknown', 'dontcare', 'declined')",
                           name="ck_clarification_answers_status"),
        sa.CheckConstraint("scope IN ('task', 'profile')", name="ck_clarification_answers_scope"),
    )
    op.create_index("uq_clarification_answers_current", "clarification_answers", ["user_id", "topic", "fact"],
                    unique=True, postgresql_where=sa.text("superseded_at IS NULL"))
    op.create_index("ix_clarification_answers_user_topic", "clarification_answers", ["user_id", "topic"])

    op.create_table(
        "memory_extraction_jobs",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_turn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("turns_waiting", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attempts", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.String(200), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_memory_extraction_jobs_due", "memory_extraction_jobs", ["due_at"])


def downgrade() -> None:
    op.drop_index("ix_memory_extraction_jobs_due", table_name="memory_extraction_jobs")
    op.drop_table("memory_extraction_jobs")
    op.drop_index("ix_clarification_answers_user_topic", table_name="clarification_answers")
    op.drop_index("uq_clarification_answers_current", table_name="clarification_answers")
    op.drop_table("clarification_answers")
