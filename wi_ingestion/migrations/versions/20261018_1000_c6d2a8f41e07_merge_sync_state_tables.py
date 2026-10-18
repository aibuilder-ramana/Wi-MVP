"""merge gmail_sync_state + calendar_sync_state into connector_sync_state

One connector-agnostic checkpoint table keyed by (connection_id,
connector_type, resource_key), so a future connector needs no new table -
see wi_data_access/models/sync_state.py. Existing checkpoints are copied
across (Gmail history_id and Calendar sync_token both become sync_token),
so no connection's sync restarts from scratch. downgrade() copies them
back the same way.

Revision ID: c6d2a8f41e07
Revises: 7b3e5d1a9c42
Create Date: 2026-10-18 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c6d2a8f41e07'
down_revision: Union[str, None] = '7b3e5d1a9c42'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'connector_sync_state',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('connection_id', sa.Uuid(), nullable=False),
        sa.Column('connector_type', sa.String(length=50), nullable=False),
        sa.Column('resource_key', sa.String(length=255), nullable=False, server_default=''),
        sa.Column('resource_name', sa.String(length=255), nullable=True),
        sa.Column('sync_token', sa.Text(), nullable=True),
        sa.Column('sync_status', sa.String(length=30), nullable=False),
        sa.Column('channel_id', sa.String(length=255), nullable=True),
        sa.Column('channel_resource_id', sa.String(length=255), nullable=True),
        sa.Column('channel_expiration_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_full_sync_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_incremental_sync_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_successful_sync_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_error_code', sa.String(length=100), nullable=True),
        sa.Column('last_error_message', sa.Text(), nullable=True),
        sa.Column('extra', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['connection_id'], ['google_connections.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('connection_id', 'connector_type', 'resource_key', name='uq_connector_sync_state'),
    )
    op.create_index('ix_connector_sync_state_sync_status', 'connector_sync_state', ['sync_status'], unique=False)

    # An empty history_id was the old table's "no checkpoint yet" value
    # (NOT NULL column) - carried over as NULL, which the connectors
    # already treat the same way.
    op.execute("""
        INSERT INTO connector_sync_state (
            id, connection_id, connector_type, resource_key, sync_token, sync_status,
            channel_expiration_at, last_full_sync_at, last_incremental_sync_at,
            last_successful_sync_at, last_error_code, last_error_message, created_at, updated_at
        )
        SELECT gen_random_uuid(), connection_id, 'gmail', '', NULLIF(history_id, ''), sync_status,
            watch_expiration_at, last_full_sync_at, last_incremental_sync_at,
            last_successful_sync_at, last_error_code, last_error_message, now(), now()
        FROM gmail_sync_state
    """)
    op.execute("""
        INSERT INTO connector_sync_state (
            id, connection_id, connector_type, resource_key, resource_name, sync_token, sync_status,
            channel_id, channel_resource_id, channel_expiration_at, last_full_sync_at,
            last_incremental_sync_at, last_successful_sync_at, last_error_code,
            last_error_message, created_at, updated_at
        )
        SELECT id, connection_id, 'calendar', calendar_id, calendar_name, sync_token, sync_status,
            channel_id, resource_id, channel_expiration_at, last_full_sync_at,
            last_incremental_sync_at, last_successful_sync_at, last_error_code,
            last_error_message, now(), now()
        FROM calendar_sync_state
    """)

    op.drop_table('gmail_sync_state')
    op.drop_table('calendar_sync_state')


def downgrade() -> None:
    op.create_table(
        'calendar_sync_state',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('connection_id', sa.Uuid(), nullable=False),
        sa.Column('calendar_id', sa.String(length=255), nullable=False),
        sa.Column('calendar_name', sa.String(length=255), nullable=True),
        sa.Column('sync_token', sa.Text(), nullable=True),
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
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('connection_id', 'calendar_id', name='uq_connection_calendar'),
    )
    op.create_index('ix_calendar_sync_state_connection_id', 'calendar_sync_state', ['connection_id'], unique=False)
    op.create_index('ix_calendar_sync_state_status', 'calendar_sync_state', ['sync_status'], unique=False)
    op.create_table(
        'gmail_sync_state',
        sa.Column('connection_id', sa.Uuid(), nullable=False),
        sa.Column('history_id', sa.String(length=100), nullable=False),
        sa.Column('watch_expiration_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_full_sync_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_incremental_sync_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_successful_sync_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('sync_status', sa.String(), nullable=False),
        sa.Column('last_error_code', sa.String(length=100), nullable=True),
        sa.Column('last_error_message', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['connection_id'], ['google_connections.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('connection_id'),
    )

    op.execute("""
        INSERT INTO gmail_sync_state (
            connection_id, history_id, watch_expiration_at, last_full_sync_at,
            last_incremental_sync_at, last_successful_sync_at, sync_status,
            last_error_code, last_error_message
        )
        SELECT connection_id, COALESCE(sync_token, ''), channel_expiration_at, last_full_sync_at,
            last_incremental_sync_at, last_successful_sync_at, sync_status,
            last_error_code, last_error_message
        FROM connector_sync_state WHERE connector_type = 'gmail'
    """)
    op.execute("""
        INSERT INTO calendar_sync_state (
            id, connection_id, calendar_id, calendar_name, sync_token, channel_id, resource_id,
            channel_expiration_at, last_full_sync_at, last_incremental_sync_at,
            last_successful_sync_at, sync_status, last_error_code, last_error_message
        )
        SELECT id, connection_id, resource_key, resource_name, sync_token, channel_id, channel_resource_id,
            channel_expiration_at, last_full_sync_at, last_incremental_sync_at,
            last_successful_sync_at, sync_status, last_error_code, last_error_message
        FROM connector_sync_state WHERE connector_type = 'calendar'
    """)

    op.drop_index('ix_connector_sync_state_sync_status', table_name='connector_sync_state')
    op.drop_table('connector_sync_state')
