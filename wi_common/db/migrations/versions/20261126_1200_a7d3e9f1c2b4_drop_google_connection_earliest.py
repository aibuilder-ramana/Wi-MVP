"""drop google_connections.earliest_gmail_at / earliest_calendar_at

They recorded how far back a connection's mail and calendar had been
imported, for wi_rag's "is the requested range fully imported?" check.
Wi now answers from a live Gmail search and only ingests mail from the
moment an account is connected, so nothing reads them; the check and the
code that kept them up to date are removed in the same change.

Order: deploy the code first (it no longer maps these columns), then run
this migration.

Revision ID: a7d3e9f1c2b4
Revises: c4e8a2d6f1b9
Create Date: 2026-11-26 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7d3e9f1c2b4'
down_revision: Union[str, None] = 'c4e8a2d6f1b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_column('google_connections', 'earliest_gmail_at')
    op.drop_column('google_connections', 'earliest_calendar_at')


def downgrade() -> None:
    op.add_column('google_connections', sa.Column('earliest_calendar_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('google_connections', sa.Column('earliest_gmail_at', sa.DateTime(timezone=True), nullable=True))
