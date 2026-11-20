"""llm_usage: LLM usage per day, user, feature and model

The per-user breakdown behind llm_daily_spend's total, written by
llm_gateway/budget.py in the same statement. user_id is NULL for work no
user triggered; the unique index is NULLS NOT DISTINCT (Postgres 15+) so
those rows aggregate like any other. Additive only: existing code never
reads or writes this table, so it is safe to apply before the deploy.

Revision ID: a7c2e9f4b1d3
Revises: e4b7c1a9d2f3
Create Date: 2026-11-20 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'a7c2e9f4b1d3'
down_revision: Union[str, None] = 'e4b7c1a9d2f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'llm_usage',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('feature', sa.String(length=64), nullable=False),
        sa.Column('model', sa.String(length=128), nullable=False),
        sa.Column('calls', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('input_tokens', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('output_tokens', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('cost_usd', sa.Numeric(14, 6), nullable=False, server_default='0'),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'uq_llm_usage_day_user_feature_model', 'llm_usage', ['day', 'user_id', 'feature', 'model'],
        unique=True, postgresql_nulls_not_distinct=True,
    )
    op.create_index('ix_llm_usage_user_id_day', 'llm_usage', ['user_id', 'day'])


def downgrade() -> None:
    op.drop_index('ix_llm_usage_user_id_day', table_name='llm_usage')
    op.drop_index('uq_llm_usage_day_user_feature_model', table_name='llm_usage')
    op.drop_table('llm_usage')
