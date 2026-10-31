"""drop gmail_messages, gmail_threads, calendar_events

Their content was already duplicated once wi_producer's processors
started writing sender/recipients/labels/thread_id (gmail) and
organizer/attendees/title/location/start_time/timezone (calendar) into
IngestionDocument.doc_metadata, and the actual email/event body was
already in cold storage (content_location), never in these tables -
Postgres only ever held metadata. Two real things these tables provided
that doc_metadata alone doesn't replace are handled by this same
migration:

1. IngestionDocument.source_id *was* gmail_messages.id / calendar_events.id
   - an id that only existed because the row was inserted. Going forward,
   source_id is a deterministic uuid5 derived straight from the
   provider's own id (see wi_producer/persistence.py's
   gmail_source_id/calendar_source_id - same namespace constant as here,
   must never change). Existing rows are backfilled below to the new
   scheme *before* the tables they were computed from are dropped -
   skipping this would make every already-synced email/event look "new"
   on the next sync, re-uploading to S3 and creating duplicate Graphiti
   episodes for a user's entire historical corpus.
2. wi_answer_query's CheckDataCompleteness (and wi_demo's copy) used to
   MIN()-scan gmail_messages.internal_date / calendar_events.start_time
   per user. Replaced by two maintained columns on google_connections
   (earliest_gmail_at/earliest_calendar_at - see persistence.py's
   update_earliest_reference_time), backfilled here from the same data
   before it's dropped.

Known, accepted regressions from this migration (not fixed here):
- wi_personfinder/signals.py's direct join against these tables is gone;
  it now returns no candidates until rebuilt against the ingestion event
  log (see wi_personfinder/ingestion_consumer.py).
- wi_nudges/repository.py's calendar_timezone() now scans
  IngestionDocument.doc_metadata (unindexed) instead of the old indexed
  calendar_events.timezone column - correct, just slower.

Revision ID: e7a2f5c9d816
Revises: a2f4c8e1b930
Create Date: 2026-10-31 14:00:00.000000

"""
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'e7a2f5c9d816'
down_revision: Union[str, None] = 'a2f4c8e1b930'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Must exactly match wi_producer/persistence.py's _SOURCE_ID_NAMESPACE -
# this is the one-time backfill that constant's own comment refers to.
_SOURCE_ID_NAMESPACE = uuid.UUID("c3c1a9b4-6e82-4f3a-9b1d-2a7e5f8d0c41")


def _gmail_source_id(connection_id, google_message_id: str) -> uuid.UUID:
    return uuid.uuid5(_SOURCE_ID_NAMESPACE, f"gmail:{connection_id}:{google_message_id}")


def _calendar_source_id(connection_id, calendar_id: str, google_event_id: str) -> uuid.UUID:
    return uuid.uuid5(_SOURCE_ID_NAMESPACE, f"calendar:{connection_id}:{calendar_id}:{google_event_id}")


def upgrade() -> None:
    conn = op.get_bind()

    op.add_column('google_connections', sa.Column('earliest_gmail_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('google_connections', sa.Column('earliest_calendar_at', sa.DateTime(timezone=True), nullable=True))

    conn.execute(sa.text("""
        UPDATE google_connections gc
        SET earliest_gmail_at = sub.min_date
        FROM (SELECT connection_id, MIN(internal_date) AS min_date FROM gmail_messages GROUP BY connection_id) sub
        WHERE gc.id = sub.connection_id
    """))
    conn.execute(sa.text("""
        UPDATE google_connections gc
        SET earliest_calendar_at = sub.min_date
        FROM (SELECT connection_id, MIN(start_time) AS min_date FROM calendar_events GROUP BY connection_id) sub
        WHERE gc.id = sub.connection_id
    """))

    # Backfill IngestionDocument.source_id to the new deterministic scheme,
    # in Python (uuid5 has no simple native Postgres equivalent without an
    # extension this repo doesn't otherwise need) - one UPDATE per row, but
    # this only ever runs once, now, while gmail_messages/calendar_events
    # (the only source of the old source_id -> provider-id mapping) still
    # exist.
    gmail_rows = conn.execute(sa.text("""
        SELECT doc.id AS doc_id, gm.connection_id AS connection_id, gm.google_message_id AS google_message_id
        FROM ingestion_documents doc
        JOIN gmail_messages gm ON gm.id = doc.source_id
        WHERE doc.source_type = 'GMAIL_MESSAGE'
    """)).fetchall()
    for row in gmail_rows:
        new_source_id = _gmail_source_id(row.connection_id, row.google_message_id)
        conn.execute(
            sa.text("UPDATE ingestion_documents SET source_id = :sid WHERE id = :did"),
            {"sid": str(new_source_id), "did": str(row.doc_id)},
        )

    calendar_rows = conn.execute(sa.text("""
        SELECT doc.id AS doc_id, ce.connection_id AS connection_id,
               ce.calendar_id AS calendar_id, ce.google_event_id AS google_event_id
        FROM ingestion_documents doc
        JOIN calendar_events ce ON ce.id = doc.source_id
        WHERE doc.source_type = 'CALENDAR_EVENT'
    """)).fetchall()
    for row in calendar_rows:
        new_source_id = _calendar_source_id(row.connection_id, row.calendar_id, row.google_event_id)
        conn.execute(
            sa.text("UPDATE ingestion_documents SET source_id = :sid WHERE id = :did"),
            {"sid": str(new_source_id), "did": str(row.doc_id)},
        )

    op.drop_index('ix_gmail_messages_thread_id', table_name='gmail_messages')
    op.drop_index('ix_gmail_messages_connection_id', table_name='gmail_messages')
    op.drop_index('ix_gmail_messages_internal_date', table_name='gmail_messages')
    op.drop_table('gmail_messages')

    op.drop_index('ix_gmail_threads_user_id', table_name='gmail_threads')
    op.drop_index('ix_gmail_threads_connection_id', table_name='gmail_threads')
    op.drop_index('ix_gmail_threads_last_message_at', table_name='gmail_threads')
    op.drop_table('gmail_threads')

    op.drop_index('ix_calendar_events_connection_id', table_name='calendar_events')
    op.drop_index('ix_calendar_events_start_time', table_name='calendar_events')
    op.drop_index('ix_calendar_events_user_id', table_name='calendar_events')
    op.drop_index('ix_calendar_events_calendar_id', table_name='calendar_events')
    op.drop_table('calendar_events')


def downgrade() -> None:
    # Data (rows, source_id backfill, earliest_* values) is not restored -
    # only the schema. A downgrade after this has run in production means
    # accepting a full resync to repopulate these tables.
    op.create_table(
        'calendar_events',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('connection_id', sa.UUID(), nullable=False),
        sa.Column('calendar_id', sa.String(length=255), nullable=False),
        sa.Column('google_event_id', sa.String(length=512), nullable=False),
        sa.Column('google_etag', sa.String(length=255), nullable=True),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('title', sa.Text(), nullable=True),
        sa.Column('location', sa.Text(), nullable=True),
        sa.Column('start_time', sa.DateTime(timezone=True), nullable=False),
        sa.Column('end_time', sa.DateTime(timezone=True), nullable=False),
        sa.Column('timezone', sa.String(length=100), nullable=True),
        sa.Column('is_all_day', sa.Boolean(), nullable=False),
        sa.Column('organizer_email', sa.String(length=320), nullable=True),
        sa.Column('html_link', sa.Text(), nullable=True),
        sa.Column('recurrence', sa.ARRAY(sa.String()), nullable=True),
        sa.Column('attendees', postgresql.JSONB(), nullable=True),
        sa.Column('google_updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['connection_id'], ['google_connections.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('connection_id', 'calendar_id', 'google_event_id', name='uq_connection_calendar_event'),
    )
    op.create_index('ix_calendar_events_calendar_id', 'calendar_events', ['calendar_id'])
    op.create_index('ix_calendar_events_user_id', 'calendar_events', ['user_id'])
    op.create_index('ix_calendar_events_start_time', 'calendar_events', ['start_time'])
    op.create_index('ix_calendar_events_connection_id', 'calendar_events', ['connection_id'])

    op.create_table(
        'gmail_threads',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('connection_id', sa.UUID(), nullable=False),
        sa.Column('google_thread_id', sa.String(length=255), nullable=False),
        sa.Column('subject', sa.Text(), nullable=True),
        sa.Column('last_message_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('message_count', sa.Integer(), nullable=False),
        sa.Column('snippet', sa.Text(), nullable=True),
        sa.Column('labels', sa.ARRAY(sa.String()), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['connection_id'], ['google_connections.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('connection_id', 'google_thread_id', name='uq_connection_thread'),
    )
    op.create_index('ix_gmail_threads_last_message_at', 'gmail_threads', ['last_message_at'])
    op.create_index('ix_gmail_threads_connection_id', 'gmail_threads', ['connection_id'])
    op.create_index('ix_gmail_threads_user_id', 'gmail_threads', ['user_id'])

    op.create_table(
        'gmail_messages',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('thread_id', sa.UUID(), nullable=False),
        sa.Column('connection_id', sa.UUID(), nullable=False),
        sa.Column('google_message_id', sa.String(length=255), nullable=False),
        sa.Column('google_history_id', sa.String(length=100), nullable=False),
        sa.Column('sender_email', sa.String(length=320), nullable=False),
        sa.Column('sender_name', sa.String(length=255), nullable=True),
        sa.Column('recipients', postgresql.JSONB(), nullable=False),
        sa.Column('cc', postgresql.JSONB(), nullable=False),
        sa.Column('bcc', postgresql.JSONB(), nullable=False),
        sa.Column('subject', sa.Text(), nullable=True),
        sa.Column('internal_date', sa.DateTime(timezone=True), nullable=False),
        sa.Column('labels', sa.ARRAY(sa.String()), nullable=False),
        sa.Column('is_deleted', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['thread_id'], ['gmail_threads.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['connection_id'], ['google_connections.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('connection_id', 'google_message_id', name='uq_connection_message'),
    )
    op.create_index('ix_gmail_messages_internal_date', 'gmail_messages', ['internal_date'])
    op.create_index('ix_gmail_messages_connection_id', 'gmail_messages', ['connection_id'])
    op.create_index('ix_gmail_messages_thread_id', 'gmail_messages', ['thread_id'])

    op.drop_column('google_connections', 'earliest_calendar_at')
    op.drop_column('google_connections', 'earliest_gmail_at')
