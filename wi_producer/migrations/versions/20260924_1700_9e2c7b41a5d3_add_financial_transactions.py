"""add financial_transactions

Revision ID: 9e2c7b41a5d3
Revises: 4776b62f7af7
Create Date: 2026-09-24 17:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9e2c7b41a5d3'
down_revision: Union[str, None] = '4776b62f7af7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'financial_transactions',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('connection_id', sa.UUID(), nullable=False),
        sa.Column('raw_item_id', sa.String(length=255), nullable=False),
        sa.Column('bank', sa.String(length=100), nullable=True),
        sa.Column('merchant', sa.String(length=255), nullable=False),
        sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('currency', sa.String(length=10), nullable=False),
        sa.Column('transaction_type', sa.String(length=20), nullable=False),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['connection_id'], ['google_connections.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('connection_id', 'raw_item_id', name='uq_connection_raw_item_finance'),
    )
    op.create_index('ix_financial_transactions_user_id', 'financial_transactions', ['user_id'])
    op.create_index('ix_financial_transactions_occurred_at', 'financial_transactions', ['occurred_at'])
    op.create_index('ix_financial_transactions_merchant', 'financial_transactions', ['merchant'])


def downgrade() -> None:
    op.drop_index('ix_financial_transactions_merchant', table_name='financial_transactions')
    op.drop_index('ix_financial_transactions_occurred_at', table_name='financial_transactions')
    op.drop_index('ix_financial_transactions_user_id', table_name='financial_transactions')
    op.drop_table('financial_transactions')
