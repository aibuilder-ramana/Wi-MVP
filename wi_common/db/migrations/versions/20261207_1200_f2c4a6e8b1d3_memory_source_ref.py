"""user_memories.source_ref, user_preferences.source_ref (P11): where each
saved fact came from - the user's chat message id, or the
user_profile_imports row for one approved in Claude/ChatGPT. Nullable, no
default, no backfill: older rows simply don't say.

Revision ID: f2c4a6e8b1d3
Revises: e8a3f1c5b7d9
Create Date: 2026-12-07 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'f2c4a6e8b1d3'
down_revision: Union[str, Sequence[str], None] = 'e8a3f1c5b7d9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('user_memories', sa.Column('source_ref', sa.String(length=64), nullable=True))
    op.add_column('user_preferences', sa.Column('source_ref', sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column('user_preferences', 'source_ref')
    op.drop_column('user_memories', 'source_ref')
