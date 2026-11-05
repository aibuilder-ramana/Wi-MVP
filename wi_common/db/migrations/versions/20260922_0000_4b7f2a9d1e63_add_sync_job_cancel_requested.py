"""add sync_jobs.cancel_requested

Revision ID: 4b7f2a9d1e63
Revises: 6e9b2c4d8f13
Create Date: 2026-09-22 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4b7f2a9d1e63'
down_revision: Union[str, None] = '6e9b2c4d8f13'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'sync_jobs',
        sa.Column('cancel_requested', sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column('sync_jobs', 'cancel_requested')
