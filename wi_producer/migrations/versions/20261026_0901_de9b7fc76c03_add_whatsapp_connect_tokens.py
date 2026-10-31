"""add whatsapp_connect_tokens

Single-use, short-lived tokens minted by wi_super_root and sent to a
user as a clickable link, consumed by wi_web_service's GET
/connect/whatsapp/{token} to issue a real session cookie (no OTP) and
redirect straight into the existing Google OAuth consent flow. See
wi_data_access/models/operational.py's WhatsAppConnectToken docstring
for why this is a new table rather than reusing whatsapp_link_codes
(that one is demo-only and the opposite direction - inbound, not
outbound).

Revision ID: de9b7fc76c03
Revises: acbeed700769
Create Date: 2026-10-26 09:01:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'de9b7fc76c03'
down_revision: Union[str, None] = 'acbeed700769'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'whatsapp_connect_tokens',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('token', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('consumed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token', name='uq_whatsapp_connect_tokens_token'),
    )
    op.create_index('ix_whatsapp_connect_tokens_user_id', 'whatsapp_connect_tokens', ['user_id'], unique=False)
    op.create_index('ix_whatsapp_connect_tokens_token', 'whatsapp_connect_tokens', ['token'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_whatsapp_connect_tokens_token', table_name='whatsapp_connect_tokens')
    op.drop_index('ix_whatsapp_connect_tokens_user_id', table_name='whatsapp_connect_tokens')
    op.drop_table('whatsapp_connect_tokens')
