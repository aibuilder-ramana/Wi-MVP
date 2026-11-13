"""Wi Expert replaces Wi Social

Adds expert_recommendations (one row per Wi Expert card sent on WhatsApp,
read by the /expert/{token} page) and drops social_match_candidates, the
short-lived Wi Social button-tap handoff, which nothing uses any more. Its
rows were 24-hour mock matches, so nothing of value is lost.

Revision ID: e7a3b9c2f4d6
Revises: c5f2a7e9d1b3
Create Date: 2026-11-11 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'e7a3b9c2f4d6'
down_revision: Union[str, None] = 'c5f2a7e9d1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'expert_recommendations',
        sa.Column('token', sa.String(length=32), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('expert_id', sa.String(length=64), nullable=False),
        sa.Column('question', sa.Text(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('paid_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('token'),
    )
    op.create_index('ix_expert_recommendations_user_id', 'expert_recommendations', ['user_id'])
    op.drop_table('social_match_candidates')


def downgrade() -> None:
    op.create_table(
        'social_match_candidates',
        sa.Column('match_id', sa.String(length=16), nullable=False),
        sa.Column('from_number', sa.String(length=20), nullable=False),
        sa.Column('candidate', postgresql.JSONB(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('match_id'),
    )
    op.drop_index('ix_expert_recommendations_user_id', table_name='expert_recommendations')
    op.drop_table('expert_recommendations')
