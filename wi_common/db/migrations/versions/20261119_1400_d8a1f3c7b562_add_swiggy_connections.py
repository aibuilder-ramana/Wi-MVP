"""add swiggy_connections

Swiggy Builders Club MCP integration - see wi_common/db/models/
swiggy_connection.py. One row per user's connected real Swiggy account
(phone+OTP login on Swiggy's own consent page, not a Wi credential).

Revision ID: d8a1f3c7b562
Revises: c5e9a2d4f7b1
Create Date: 2026-11-19 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'd8a1f3c7b562'
down_revision: Union[str, None] = 'c5e9a2d4f7b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'swiggy_connections',
        sa.Column('id', sa.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', sa.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('encrypted_access_token', sa.Text(), nullable=False),
        sa.Column('encrypted_refresh_token', sa.Text(), nullable=False),
        sa.Column('access_token_expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('granted_scopes', postgresql.ARRAY(sa.String()), nullable=False),
        sa.Column('status', sa.Enum('ACTIVE', 'REAUTH_REQUIRED', 'DISCONNECTED', 'ERROR', name='swiggyconnectionstatus'), nullable=False),
        sa.Column('connected_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_token_refresh_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('disconnected_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_swiggy_connections_user_id', 'swiggy_connections', ['user_id'])
    op.create_index('ix_swiggy_connections_status', 'swiggy_connections', ['status'])


def downgrade() -> None:
    op.drop_index('ix_swiggy_connections_status', table_name='swiggy_connections')
    op.drop_index('ix_swiggy_connections_user_id', table_name='swiggy_connections')
    op.drop_table('swiggy_connections')
