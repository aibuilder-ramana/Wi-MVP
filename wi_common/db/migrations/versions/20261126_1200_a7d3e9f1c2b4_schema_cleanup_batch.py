"""schema cleanup batch: unused ingestion tables and columns

One migration for every removal decided on 2026-11-26 (see
docs/architecture/DATABASE_TABLES.md section 12):

- google_connections.earliest_gmail_at / earliest_calendar_at: how far back
  mail had been imported. Wi answers from a live Gmail search and ingests
  only from the moment an account is connected; their one reader (wi_rag's
  data-completeness step) is gone.
- ingestion_item_events: a per-item log nothing read. Per-item outcomes are
  the wi.sync.items metric.
- sync_jobs: a row per sync run. The run's outcome is the wi.sync.runs
  metric (the "Syncs failing" alert) and a log line; cancelling a running
  sync is in-process (wi_connectors/core/running.py).
- ingestion_event_failures: retry bookkeeping from before Kafka (dead).
- ingestion_event_cursors: the outbox relay's bookmark. The relay now
  deletes each outbox row once Kafka has acknowledged it, so the rows left
  in ingestion_events are exactly the unsent ones. Rows the old relay had
  already sent (content and metadata cleared) are deleted here.

Order: deploy the code to every service first (it uses none of this), then
run this migration.

Revision ID: a7d3e9f1c2b4
Revises: c4e8a2d6f1b9
Create Date: 2026-11-26 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'a7d3e9f1c2b4'
down_revision: Union[str, None] = 'c4e8a2d6f1b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_column('google_connections', 'earliest_gmail_at')
    op.drop_column('google_connections', 'earliest_calendar_at')
    op.drop_table('ingestion_item_events')      # references sync_jobs: dropped first
    op.drop_table('sync_jobs')
    op.drop_table('ingestion_event_failures')   # references ingestion_events
    op.drop_table('ingestion_event_cursors')
    # Sent by the old cursor-based relay; empty shells (no content, no metadata).
    op.execute("DELETE FROM ingestion_events WHERE event_metadata IS NULL")


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
    ]


def downgrade() -> None:
    """Recreates the tables empty (their rows are not restored) and the two columns."""
    op.create_table(
        'ingestion_event_cursors',
        sa.Column('consumer_name', sa.String(length=64), primary_key=True),
        sa.Column('last_processed_event_id', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
    )
    op.create_table(
        'ingestion_event_failures',
        sa.Column('consumer_name', sa.String(length=64), primary_key=True),
        sa.Column('event_id', sa.BigInteger(), sa.ForeignKey('ingestion_events.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('attempt_count', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('last_attempted_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
    )
    op.create_table(
        'sync_jobs',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('connection_id', postgresql.UUID(as_uuid=True),
                  sa.ForeignKey('google_connections.id', ondelete='CASCADE'), nullable=False),
        sa.Column('provider', sa.String(), nullable=False, server_default='GOOGLE'),
        sa.Column('resource_type', sa.String(length=50), nullable=False),
        sa.Column('sync_type', sa.String(), nullable=False, server_default='INCREMENTAL'),
        sa.Column('status', sa.String(), nullable=False, server_default='QUEUED'),
        sa.Column('cancel_requested', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('records_processed', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('records_created', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('records_updated', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('records_deleted', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('error_message', sa.Text(), nullable=True),
        *_timestamps(),
    )
    for column in ('user_id', 'connection_id', 'status', 'created_at'):
        op.create_index(f'ix_sync_jobs_{column}', 'sync_jobs', [column])
    op.create_table(
        'ingestion_item_events',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('sync_job_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('sync_jobs.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('connector_type', sa.String(length=50), nullable=False),
        sa.Column('item_title', sa.String(length=300), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        *_timestamps(),
    )
    for column in ('sync_job_id', 'user_id', 'created_at'):
        op.create_index(f'ix_ingestion_item_events_{column}', 'ingestion_item_events', [column])
    op.add_column('google_connections', sa.Column('earliest_calendar_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('google_connections', sa.Column('earliest_gmail_at', sa.DateTime(timezone=True), nullable=True))
