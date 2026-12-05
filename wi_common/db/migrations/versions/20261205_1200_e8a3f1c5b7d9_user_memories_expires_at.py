"""user_memories.expires_at: short-term facts ("In Delhi until Fri 12 Dec")
end on their own - recall skips them after that day and the retention sweep
deletes them. Nullable, no default: every existing memory stays lasting.

Revision ID: e8a3f1c5b7d9
Revises: d4b6e2a8c1f5
Create Date: 2026-12-05 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'e8a3f1c5b7d9'
down_revision: Union[str, Sequence[str], None] = 'd4b6e2a8c1f5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('user_memories', sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('user_memories', 'expires_at')
