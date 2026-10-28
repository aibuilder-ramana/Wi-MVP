"""drop oauth_events

Per explicit direction: fold OAuth failure tracking into
google_connections directly rather than a separate event-log table.
Only one of the 6 defined OAuthEventType values was ever actually
written (TOKEN_REFRESH_FAILED, by wi_super_root/agent/tools/
_google_connection.py's _record_refresh_failure) - the other 5
(CONNECTED, REAUTHORIZED, REAUTH_REQUIRED, DISCONNECTED, REVOKED) were
defined but never written anywhere. Flipping GoogleConnection.status to
REAUTH_REQUIRED is itself the persisted signal now; TimestampMixin's
updated_at already auto-bumps on that same write, so "did this fail,
roughly when" stays answerable from the connection row alone - no
second table needed for a single-column signal. Also drops the
OAuthEventType enum (wi_data_access/models/enums.py) and the
dashboard's OAuth summary card (wi_web_service/api/internal.py), both
now fully unused.

Revision ID: 1f6be6daa45d
Revises: 997d258a6a7a
Create Date: 2026-10-28 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1f6be6daa45d'
down_revision: Union[str, None] = '997d258a6a7a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index('ix_oauth_events_user_id', table_name='oauth_events')
    op.drop_index('ix_oauth_events_connection_id', table_name='oauth_events')
    op.drop_index('ix_oauth_events_event_type', table_name='oauth_events')
    op.drop_index('ix_oauth_events_created_at', table_name='oauth_events')
    op.drop_table('oauth_events')


def downgrade() -> None:
    op.create_table(
        'oauth_events',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=True),
        sa.Column('connection_id', sa.UUID(), nullable=True),
        sa.Column('event_type', sa.String(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['connection_id'], ['google_connections.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_oauth_events_user_id', 'oauth_events', ['user_id'])
    op.create_index('ix_oauth_events_connection_id', 'oauth_events', ['connection_id'])
    op.create_index('ix_oauth_events_event_type', 'oauth_events', ['event_type'])
    op.create_index('ix_oauth_events_created_at', 'oauth_events', ['created_at'])
