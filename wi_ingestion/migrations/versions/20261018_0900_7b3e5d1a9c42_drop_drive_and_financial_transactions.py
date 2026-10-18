"""drop drive_files, drive_sync_state, financial_transactions

Wi only ingests Gmail and Calendar - the Drive connector never had a
processor registered (nothing ever wrote drive_files), and
financial_transactions lost its only writer when the ingestion-time
finance extractor was removed 2026-09-30.

downgrade() recreates the empty tables only - any rows dropped here are
not restored.

Revision ID: 7b3e5d1a9c42
Revises: 01d81b9c3e4d
Create Date: 2026-10-18 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '7b3e5d1a9c42'
down_revision: Union[str, None] = '01d81b9c3e4d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_table('financial_transactions')
    op.drop_table('drive_files')
    op.drop_table('drive_sync_state')


def downgrade() -> None:
    op.create_table(
        'drive_sync_state',
        sa.Column('connection_id', sa.Uuid(), nullable=False),
        sa.Column('scope_type', sa.String(), nullable=False),
        sa.Column('drive_id', sa.String(length=255), nullable=True),
        sa.Column('start_page_token', sa.Text(), nullable=True),
        sa.Column('page_token', sa.Text(), nullable=True),
        sa.Column('channel_id', sa.String(length=255), nullable=True),
        sa.Column('resource_id', sa.String(length=255), nullable=True),
        sa.Column('channel_expiration_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_full_sync_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_incremental_sync_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_successful_sync_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('sync_status', sa.String(), nullable=False),
        sa.Column('last_error_code', sa.String(length=100), nullable=True),
        sa.Column('last_error_message', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['connection_id'], ['google_connections.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('connection_id'),
    )
    op.create_table(
        'drive_files',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('connection_id', sa.Uuid(), nullable=False),
        sa.Column('google_file_id', sa.String(length=255), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('mime_type', sa.String(length=255), nullable=False),
        sa.Column('file_type', sa.String(), nullable=False),
        sa.Column('parent_ids', postgresql.ARRAY(sa.String()), nullable=False),
        sa.Column('drive_id', sa.String(length=255), nullable=True),
        sa.Column('owners', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('permissions', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('web_view_link', sa.Text(), nullable=True),
        sa.Column('size_bytes', sa.Integer(), nullable=True),
        sa.Column('md5_checksum', sa.String(length=64), nullable=True),
        sa.Column('created_time', sa.DateTime(timezone=True), nullable=False),
        sa.Column('modified_time', sa.DateTime(timezone=True), nullable=False),
        sa.Column('trashed', sa.Boolean(), nullable=False),
        sa.Column('version', sa.String(length=100), nullable=True),
        sa.Column('head_revision_id', sa.String(length=255), nullable=True),
        sa.Column('is_deleted', sa.Boolean(), nullable=False),
        sa.Column('raw_metadata', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['connection_id'], ['google_connections.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('connection_id', 'google_file_id', name='uq_connection_drive_file'),
    )
    op.create_index('ix_drive_files_connection_id', 'drive_files', ['connection_id'], unique=False)
    op.create_index('ix_drive_files_is_deleted', 'drive_files', ['is_deleted'], unique=False)
    op.create_index('ix_drive_files_modified_time', 'drive_files', ['modified_time'], unique=False)
    op.create_index('ix_drive_files_user_id', 'drive_files', ['user_id'], unique=False)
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
