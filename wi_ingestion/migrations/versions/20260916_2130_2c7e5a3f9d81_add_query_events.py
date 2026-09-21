"""add query_events

Revision ID: 2c7e5a3f9d81
Revises: 9a2f4c7d1e6b
Create Date: 2026-09-16 21:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2c7e5a3f9d81'
down_revision: Union[str, None] = '9a2f4c7d1e6b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'query_events',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=True),
        sa.Column('phone_number', sa.String(length=20), nullable=False),
        sa.Column('question_preview', sa.String(length=200), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_query_events_user_id', 'query_events', ['user_id'])
    op.create_index('ix_query_events_status', 'query_events', ['status'])
    op.create_index('ix_query_events_created_at', 'query_events', ['created_at'])


def downgrade() -> None:
    op.drop_index('ix_query_events_created_at', table_name='query_events')
    op.drop_index('ix_query_events_status', table_name='query_events')
    op.drop_index('ix_query_events_user_id', table_name='query_events')
    op.drop_table('query_events')
