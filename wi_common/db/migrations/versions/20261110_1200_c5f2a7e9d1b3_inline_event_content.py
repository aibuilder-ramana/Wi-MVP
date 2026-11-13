"""no stored email content: carry it inside the ingestion event, drop S3

Gmail content is no longer stored anywhere. The outbox row
(ingestion_events) holds the cleaned text and the full metadata only until
the relay has published them to Kafka, then both columns are set to NULL.
Consumers read the content straight from the Kafka message. S3/MinIO is
gone, so every content_location column is dropped.

Existing Gmail documents are stripped to ids in the same step: their
doc_metadata loses sender, recipients, subject and labels, keeping only
connector_type, connection_id, message_id, thread_id and internal_date.
That data change is not reversible - downgrade restores the columns only.

Revision ID: c5f2a7e9d1b3
Revises: d4e8a1c6b2f9
Create Date: 2026-11-10 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'c5f2a7e9d1b3'
down_revision: Union[str, None] = 'd4e8a1c6b2f9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_KEPT_KEYS = "ARRAY['connector_type','connection_id','message_id','thread_id','internal_date']"


def upgrade() -> None:
    op.add_column('ingestion_events', sa.Column('content', sa.Text(), nullable=True))
    op.add_column('ingestion_events', sa.Column('event_metadata', postgresql.JSONB(), nullable=True))
    op.drop_column('ingestion_events', 'content_location')
    op.drop_column('ingestion_documents', 'content_location')
    op.drop_column('deadline_suggestions', 'content_location')
    # Built only from the constant _KEPT_KEYS above, never from input.
    strip_sql = (
        "UPDATE ingestion_documents SET doc_metadata = COALESCE(("
        " SELECT jsonb_object_agg(key, value) FROM jsonb_each(doc_metadata)"
        " WHERE key = ANY(" + _KEPT_KEYS + ")"  # nosec B608
        "), '{}'::jsonb) WHERE source_type = 'GMAIL_MESSAGE'"
    )
    op.execute(strip_sql)


def downgrade() -> None:
    op.add_column('deadline_suggestions', sa.Column('content_location', sa.String(length=512), nullable=True))
    op.add_column('ingestion_documents', sa.Column('content_location', sa.String(length=512), nullable=True))
    op.add_column('ingestion_events', sa.Column('content_location', sa.String(length=512), nullable=True))
    op.drop_column('ingestion_events', 'event_metadata')
    op.drop_column('ingestion_events', 'content')
