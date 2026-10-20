"""add whatsapp_link_codes

Single-use codes shown during demo.getwi.app signup's "Connect your
WhatsApp" step - see wi_data_access/models/operational.py's
WhatsAppLinkCode docstring for why this exists as its own table rather
than a User column.

Revision ID: a1b7c9e3f204
Revises: d8a4c2f6b931
Create Date: 2026-10-20 19:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1b7c9e3f204'
down_revision: Union[str, None] = 'd8a4c2f6b931'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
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


def downgrade() -> None:
    op.drop_index('ix_whatsapp_link_codes_code', table_name='whatsapp_link_codes')
    op.drop_index('ix_whatsapp_link_codes_user_id', table_name='whatsapp_link_codes')
    op.drop_table('whatsapp_link_codes')
