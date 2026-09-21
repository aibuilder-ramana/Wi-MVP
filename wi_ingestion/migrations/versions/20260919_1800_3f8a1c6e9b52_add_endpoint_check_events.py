"""add endpoint_check_events

Revision ID: 3f8a1c6e9b52
Revises: 7c1d4e9f3a2b
Create Date: 2026-09-19 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3f8a1c6e9b52'
down_revision: Union[str, None] = '7c1d4e9f3a2b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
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


def downgrade() -> None:
    op.drop_index('ix_endpoint_check_events_lookup', table_name='endpoint_check_events')
    op.drop_table('endpoint_check_events')
