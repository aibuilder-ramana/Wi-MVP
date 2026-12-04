"""user_profile_imports: the "about me" summary Claude or ChatGPT sends
through Wi's connector once the user approves it (one per user and
assistant). Additive: a new table only, nothing reads it until the code
that uses it is deployed. Cascades with the user, so account deletion
removes it.

Revision ID: a7d2c9e4b6f1
Revises: f3c8a1d5e7b9
Create Date: 2026-12-05 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7d2c9e4b6f1'
down_revision: Union[str, None] = 'f3c8a1d5e7b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'user_profile_imports',
        sa.Column('id', sa.UUID(as_uuid=True), primary_key=True),
        sa.Column('user_id', sa.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('source', sa.String(length=20), nullable=False),
        sa.Column('summary', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('user_id', 'source', name='uq_user_profile_imports_user_source'),
    )


def downgrade() -> None:
    op.drop_table('user_profile_imports')
