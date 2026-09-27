"""add demo flag and recommendation cache

Revision ID: b259c246cdfa
Revises: a3f8d61c9e42
Create Date: 2026-09-25 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


# revision identifiers, used by Alembic.
revision: str = 'b259c246cdfa'
down_revision: Union[str, None] = 'a3f8d61c9e42'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.add_column(
        'google_connections',
        sa.Column('is_demo', sa.Boolean(), nullable=False, server_default=sa.false()),
    )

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
    # hnsw, not ivfflat - ivfflat's clustering needs a meaningful number of
    # rows already present to train well, and this cache starts empty;
    # hnsw builds and queries fine from the very first row.
    op.execute(
        "CREATE INDEX ix_demo_recommendation_cache_embedding "
        "ON demo_recommendation_cache "
        "USING hnsw (question_embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.drop_index('ix_demo_recommendation_cache_embedding', table_name='demo_recommendation_cache')
    op.drop_table('demo_recommendation_cache')
    op.drop_column('google_connections', 'is_demo')
