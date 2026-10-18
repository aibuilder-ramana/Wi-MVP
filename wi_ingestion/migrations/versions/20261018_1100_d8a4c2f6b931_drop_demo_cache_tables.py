"""drop demo_recommendation_cache, demo_answer_cache

The demo-account "improvised" recommendation/answer flow these tables
backed (wi_super_root/expertise/demo_mock.py) was removed 2026-10-12 in
favor of every demo account just running the real pipeline - see
wi_data_access/models/demo_cache.py's docstring (now deleted along with
the models). Neither table ever got a reader or writer after that.

google_connections.is_demo is untouched - that column is a separate,
still-live concern (per-account demo routing), not specific to this
cache.

Both tables turned out to already be absent from the real DB (checked
directly via pg_tables before writing this) despite both having an
`upgrade()` earlier in this same migration chain that creates them -
the same kind of out-of-band drop seen with drive_files/
financial_transactions. upgrade() below uses IF EXISTS so this applies
cleanly regardless.

downgrade() recreates the empty tables only - any rows dropped here are
not restored.

Revision ID: d8a4c2f6b931
Revises: c6d2a8f41e07
Create Date: 2026-10-18 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


# revision identifiers, used by Alembic.
revision: str = 'd8a4c2f6b931'
down_revision: Union[str, None] = 'c6d2a8f41e07'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS demo_answer_cache")
    op.execute("DROP TABLE IF EXISTS demo_recommendation_cache")


def downgrade() -> None:
    op.create_table(
        'demo_recommendation_cache',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('question_text', sa.Text(), nullable=False),
        sa.Column('question_embedding', Vector(1536), nullable=False),
        sa.Column('answer_text', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.execute(
        "CREATE INDEX ix_demo_recommendation_cache_embedding "
        "ON demo_recommendation_cache "
        "USING hnsw (question_embedding vector_cosine_ops)"
    )
    op.create_table(
        'demo_answer_cache',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('question_text', sa.Text(), nullable=False),
        sa.Column('question_embedding', Vector(1536), nullable=False),
        sa.Column('answer_text', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.execute(
        "CREATE INDEX ix_demo_answer_cache_embedding "
        "ON demo_answer_cache "
        "USING hnsw (question_embedding vector_cosine_ops)"
    )
