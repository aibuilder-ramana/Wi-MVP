"""add ingestion event queue

Three tables for the producer/consumer split: wi_producer (fetch from
Gmail/Calendar, write content to cold storage, write one row here) is now
decoupled from its consumers (wi_nudges, wi_personfinder, wi_rag) - each
reads this log independently via its own cursor instead of querying
Gmail/Calendar/IngestionDocument directly, so one consumer being slow,
broken, or turned off never blocks another.

- ingestion_events: one append-only row per newly-created-or-changed
  IngestionDocument, written by wi_producer/sync/steps.py's
  RecordIngestionDocument. id is a plain autoincrement bigint (not this
  codebase's usual UUID primary key) because this table only works as a
  log if "everything after X" has a single, stable total order - see
  wi_data_access/models/ingestion_event.py's module docstring.
- ingestion_event_cursors: one row per consumer, how far it's gotten.
- ingestion_event_failures: per-(consumer, event) retry count, so a
  genuinely failing event is retried a bounded number of times before
  that consumer skips it (dead-letter) rather than getting stuck forever.

Revision ID: a2f4c8e1b930
Revises: c3e5a7b9d104
Create Date: 2026-10-31 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a2f4c8e1b930'
down_revision: Union[str, None] = 'c3e5a7b9d104'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'ingestion_events',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('source_type', sa.String(), nullable=False),
        sa.Column('source_id', sa.UUID(), nullable=False),
        sa.Column('content_location', sa.String(length=512), nullable=False),
        sa.Column('content_hash', sa.String(length=128), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_type', 'source_id', 'content_hash', name='uq_ingestion_event_source_hash'),
    )
    op.create_index('ix_ingestion_events_user_id', 'ingestion_events', ['user_id'])
    op.create_index('ix_ingestion_events_source_type', 'ingestion_events', ['source_type'])

    op.create_table(
        'ingestion_event_cursors',
        sa.Column('consumer_name', sa.String(length=64), nullable=False),
        sa.Column('last_processed_event_id', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('consumer_name'),
    )

    op.create_table(
        'ingestion_event_failures',
        sa.Column('consumer_name', sa.String(length=64), nullable=False),
        sa.Column('event_id', sa.BigInteger(), nullable=False),
        sa.Column('attempt_count', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('last_attempted_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['event_id'], ['ingestion_events.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('consumer_name', 'event_id'),
    )


def downgrade() -> None:
    op.drop_table('ingestion_event_failures')
    op.drop_table('ingestion_event_cursors')
    op.drop_index('ix_ingestion_events_source_type', table_name='ingestion_events')
    op.drop_index('ix_ingestion_events_user_id', table_name='ingestion_events')
    op.drop_table('ingestion_events')
