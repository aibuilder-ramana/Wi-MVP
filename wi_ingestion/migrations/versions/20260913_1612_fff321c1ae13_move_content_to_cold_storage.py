"""move content to cold storage

Postgres stops holding raw/normalized content entirely - it's metadata and
checkpoints only from here on. ingestion_documents.content (the text handed
to Graphiti) moves to S3/MinIO, tracked by content_location instead;
gmail_messages/calendar_events drop their raw body/description/raw_data
columns outright (not archived anywhere - the graph is the durable record
of what was extracted from them, see wi_data_access.storage).

Written by hand: autogenerate produced an empty diff here because this
project's own dev database was migrated by hand before this file existed
(see the accompanying one-off script that uploaded existing content to S3).
A database still on the previous revision needs this migration for real;
assumes a fresh/empty table for those three columns going NOT NULL - if
ever run against a database with existing content, backfill
content_location before this runs, the same way the dev database was
migrated.

Revision ID: fff321c1ae13
Revises: 08c0dbb26b46
Create Date: 2026-09-13 16:12:48.597140

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'fff321c1ae13'
down_revision: Union[str, None] = '08c0dbb26b46'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('ingestion_documents', sa.Column('content_location', sa.String(length=512), nullable=False))
    op.drop_column('ingestion_documents', 'content')

    op.drop_column('gmail_messages', 'snippet')
    op.drop_column('gmail_messages', 'body_text')
    op.drop_column('gmail_messages', 'body_html')
    op.drop_column('gmail_messages', 'raw_data')

    op.drop_column('calendar_events', 'description')
    op.drop_column('calendar_events', 'raw_data')


def downgrade() -> None:
    # Schema-shape reversal only - dropped column data is not recoverable
    # by either direction of this migration.
    op.add_column('calendar_events', sa.Column('raw_data', sa.JSON(), nullable=True))
    op.add_column('calendar_events', sa.Column('description', sa.Text(), nullable=True))

    op.add_column('gmail_messages', sa.Column('raw_data', sa.JSON(), nullable=True))
    op.add_column('gmail_messages', sa.Column('body_html', sa.Text(), nullable=True))
    op.add_column('gmail_messages', sa.Column('body_text', sa.Text(), nullable=True))
    op.add_column('gmail_messages', sa.Column('snippet', sa.Text(), nullable=True))

    op.add_column('ingestion_documents', sa.Column('content', sa.Text(), nullable=False))
    op.drop_column('ingestion_documents', 'content_location')
