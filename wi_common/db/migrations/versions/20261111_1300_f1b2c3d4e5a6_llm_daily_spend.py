"""llm_daily_spend: the daily LLM spend cap's counter

One row per UTC day with the estimated cost of every LLM and embedding call
made that day, across all services. llm_gateway/budget.py refuses new calls
once the total reaches LLM_DAILY_BUDGET_USD (default $5).

Revision ID: f1b2c3d4e5a6
Revises: e7a3b9c2f4d6
Create Date: 2026-11-11 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f1b2c3d4e5a6'
down_revision: Union[str, None] = 'e7a3b9c2f4d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'llm_daily_spend',
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('cost_usd', sa.Numeric(12, 6), nullable=False, server_default='0'),
        sa.Column('calls', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint('day'),
    )


def downgrade() -> None:
    op.drop_table('llm_daily_spend')
