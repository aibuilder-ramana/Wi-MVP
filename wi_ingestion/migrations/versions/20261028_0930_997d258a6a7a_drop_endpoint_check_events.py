"""drop endpoint_check_events

Removed along with the internal dashboard's Endpoints tab and the
install_endpoint_logging middleware that wrote to it (every service -
wi-web-service, wi-super-root, wi-demo, wi-ingestion - had this
installed). Confirmed with the user that the feature had no actual
usage worth keeping; this is the backend half of that removal (see the
wi_web_service/api/internal.py changes in the same commit for the
dashboard UI/routes, and the deletion of
wi_data_access/utils/endpoint_logging.py).

Revision ID: 997d258a6a7a
Revises: 265fdf60d6d8
Create Date: 2026-10-28 09:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '997d258a6a7a'
down_revision: Union[str, None] = '265fdf60d6d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index('ix_endpoint_check_events_lookup', table_name='endpoint_check_events')
    op.drop_table('endpoint_check_events')


def downgrade() -> None:
    op.create_table(
        'endpoint_check_events',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('service_name', sa.String(length=50), nullable=False),
        sa.Column('method', sa.String(length=10), nullable=False),
        sa.Column('path', sa.String(length=200), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('http_status', sa.Integer(), nullable=True),
        sa.Column('latency_ms', sa.Integer(), nullable=True),
        sa.Column('detail', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_endpoint_check_events_lookup', 'endpoint_check_events',
        ['service_name', 'method', 'path', 'created_at'],
    )
