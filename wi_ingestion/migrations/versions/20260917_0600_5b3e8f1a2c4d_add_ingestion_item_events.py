"""add ingestion_item_events

Revision ID: 5b3e8f1a2c4d
Revises: 2c7e5a3f9d81
Create Date: 2026-09-17 06:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5b3e8f1a2c4d'
down_revision: Union[str, None] = '2c7e5a3f9d81'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'ingestion_item_events',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('sync_job_id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('connector_type', sa.String(length=50), nullable=False),
        sa.Column('item_title', sa.String(length=300), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['sync_job_id'], ['sync_jobs.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_ingestion_item_events_sync_job_id', 'ingestion_item_events', ['sync_job_id'])
    op.create_index('ix_ingestion_item_events_user_id', 'ingestion_item_events', ['user_id'])
    op.create_index('ix_ingestion_item_events_created_at', 'ingestion_item_events', ['created_at'])


def downgrade() -> None:
    op.drop_index('ix_ingestion_item_events_created_at', table_name='ingestion_item_events')
    op.drop_index('ix_ingestion_item_events_user_id', table_name='ingestion_item_events')
    op.drop_index('ix_ingestion_item_events_sync_job_id', table_name='ingestion_item_events')
    op.drop_table('ingestion_item_events')
