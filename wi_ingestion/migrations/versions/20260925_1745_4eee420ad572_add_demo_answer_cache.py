"""add demo answer cache

Revision ID: 4eee420ad572
Revises: b259c246cdfa
Create Date: 2026-09-25 17:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


# revision identifiers, used by Alembic.
revision: str = '4eee420ad572'
down_revision: Union[str, None] = 'b259c246cdfa'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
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


def downgrade() -> None:
    op.drop_index('ix_demo_answer_cache_embedding', table_name='demo_answer_cache')
    op.drop_table('demo_answer_cache')
