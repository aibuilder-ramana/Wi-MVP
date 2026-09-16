"""add user settings fields

Revision ID: 35e1cc2fdb99
Revises: 6d2886f172a7
Create Date: 2026-09-16 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '35e1cc2fdb99'
down_revision: Union[str, None] = '6d2886f172a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('icloud_email', sa.String(length=320), nullable=True))
    op.add_column('users', sa.Column('whatsapp_number', sa.String(length=20), nullable=True))
    op.add_column(
        'users',
        sa.Column('reply_channel', sa.String(length=20), nullable=False, server_default='messages'),
    )
    op.add_column(
        'users',
        sa.Column(
            'preferences', postgresql.JSONB(astext_type=sa.Text()),
            nullable=False, server_default='{}',
        ),
    )


def downgrade() -> None:
    op.drop_column('users', 'preferences')
    op.drop_column('users', 'reply_channel')
    op.drop_column('users', 'whatsapp_number')
    op.drop_column('users', 'icloud_email')
