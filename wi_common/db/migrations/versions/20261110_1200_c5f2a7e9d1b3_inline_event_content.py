"""carry email content inside the ingestion event instead of cold storage

Gmail content is no longer written to S3. The outbox row
(ingestion_events) holds the cleaned text and the full metadata only until
the relay has published them to Kafka, then both columns are set to NULL.
Consumers read the content straight from the Kafka message.

content_location becomes optional on both tables: a new Gmail document has
no stored object.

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


def upgrade() -> None:
    op.add_column('ingestion_events', sa.Column('content', sa.Text(), nullable=True))
    op.add_column('ingestion_events', sa.Column('event_metadata', postgresql.JSONB(), nullable=True))
    op.alter_column('ingestion_events', 'content_location', existing_type=sa.String(length=512), nullable=True)
    op.alter_column('ingestion_documents', 'content_location', existing_type=sa.String(length=512), nullable=True)


def downgrade() -> None:
    op.execute("UPDATE ingestion_documents SET content_location = '' WHERE content_location IS NULL")
    op.execute("UPDATE ingestion_events SET content_location = '' WHERE content_location IS NULL")
    op.alter_column('ingestion_documents', 'content_location', existing_type=sa.String(length=512), nullable=False)
    op.alter_column('ingestion_events', 'content_location', existing_type=sa.String(length=512), nullable=False)
    op.drop_column('ingestion_events', 'event_metadata')
    op.drop_column('ingestion_events', 'content')
