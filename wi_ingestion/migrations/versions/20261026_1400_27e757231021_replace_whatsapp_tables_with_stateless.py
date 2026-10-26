"""replace whatsapp_connect_tokens/whatsapp_link_codes with stateless signing

Both tables only ever held a short-lived credential whose validity could
be checked without storage - see wi_data_access/utils/whatsapp_signing.py's
module docstring for the stateless HMAC technique replacing them (same
idea wi_web_service/auth/otp.py already used for phone-login codes).

whatsapp_connect_tokens drops with nothing to preserve - a stale,
unclicked connect link is simply dead once its token's time window
passes, same as before.

whatsapp_link_codes' one piece of real state (the captured WhatsApp
display name, needed later by a separate polling request) moves onto
users.whatsapp_linked_at + the existing users.name column - any row
whose code was already consumed before this migration has that fact
backfilled below so an in-flight demo link doesn't silently look
"not linked" after deploying this.

Revision ID: 27e757231021
Revises: de9b7fc76c03
Create Date: 2026-10-26 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '27e757231021'
down_revision: Union[str, None] = 'de9b7fc76c03'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('whatsapp_linked_at', sa.DateTime(timezone=True), nullable=True))

    # Backfill: any whatsapp_link_codes row already consumed represents a
    # real past linking event - preserve it on the user row before the
    # table disappears, rather than silently losing it.
    op.execute("""
        UPDATE users
        SET whatsapp_linked_at = whatsapp_link_codes.consumed_at,
            name = COALESCE(whatsapp_link_codes.whatsapp_display_name, users.name)
        FROM whatsapp_link_codes
        WHERE whatsapp_link_codes.user_id = users.id
          AND whatsapp_link_codes.consumed_at IS NOT NULL
    """)

    op.drop_index('ix_whatsapp_connect_tokens_token', table_name='whatsapp_connect_tokens')
    op.drop_index('ix_whatsapp_connect_tokens_user_id', table_name='whatsapp_connect_tokens')
    op.drop_table('whatsapp_connect_tokens')

    op.drop_index('ix_whatsapp_link_codes_code', table_name='whatsapp_link_codes')
    op.drop_index('ix_whatsapp_link_codes_user_id', table_name='whatsapp_link_codes')
    op.drop_table('whatsapp_link_codes')


def downgrade() -> None:
    op.create_table(
        'whatsapp_link_codes',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('code', sa.String(length=12), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('consumed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('whatsapp_display_name', sa.String(length=200), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code', name='uq_whatsapp_link_codes_code'),
    )
    op.create_index('ix_whatsapp_link_codes_user_id', 'whatsapp_link_codes', ['user_id'], unique=False)
    op.create_index('ix_whatsapp_link_codes_code', 'whatsapp_link_codes', ['code'], unique=False)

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

    op.drop_column('users', 'whatsapp_linked_at')
