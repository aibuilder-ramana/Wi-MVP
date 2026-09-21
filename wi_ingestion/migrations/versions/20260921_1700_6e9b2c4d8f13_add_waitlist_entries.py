"""add waitlist_entries

Revision ID: 6e9b2c4d8f13
Revises: 1a4d7e2f6c83
Create Date: 2026-09-21 17:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6e9b2c4d8f13'
down_revision: Union[str, None] = '1a4d7e2f6c83'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'waitlist_entries',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('phone_number', sa.String(length=20), nullable=False),
        sa.Column('email', sa.String(length=320), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('phone_number'),
    )
    op.create_index('ix_waitlist_entries_phone_number', 'waitlist_entries', ['phone_number'])


def downgrade() -> None:
    op.drop_index('ix_waitlist_entries_phone_number', table_name='waitlist_entries')
    op.drop_table('waitlist_entries')
