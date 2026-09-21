"""drop user whatsapp_number

Revision ID: 9a2f4c7d1e6b
Revises: 35e1cc2fdb99
Create Date: 2026-09-17 19:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9a2f4c7d1e6b'
down_revision: Union[str, None] = '35e1cc2fdb99'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # WhatsApp messaging always uses the sign-in phone_number now - no
    # separate number to collect or keep in sync. Confirmed 0 non-null rows
    # in production before dropping (feature shipped this same week, never
    # surfaced to a real user yet).
    op.drop_column('users', 'whatsapp_number')


def downgrade() -> None:
    op.add_column('users', sa.Column('whatsapp_number', sa.String(length=20), nullable=True))
