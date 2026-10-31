"""add user invite_code and invited_by_id

Revision ID: 1a4d7e2f6c83
Revises: 3f8a1c6e9b52
Create Date: 2026-09-21 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1a4d7e2f6c83'
down_revision: Union[str, None] = '3f8a1c6e9b52'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('invite_code', sa.String(length=16), nullable=True))
    op.add_column('users', sa.Column('invited_by_id', sa.UUID(), nullable=True))
    op.create_foreign_key(
        'fk_users_invited_by_id_users', 'users', 'users',
        ['invited_by_id'], ['id'], ondelete='SET NULL',
    )

    # Backfill any pre-existing rows with a random code before the column
    # becomes NOT NULL/unique - plenty of entropy at this table's scale.
    op.execute(
        "UPDATE users SET invite_code = substr(md5(random()::text || id::text), 1, 8) "
        "WHERE invite_code IS NULL"
    )
    op.alter_column('users', 'invite_code', nullable=False)
    op.create_unique_constraint('uq_users_invite_code', 'users', ['invite_code'])
    op.create_index('ix_users_invite_code', 'users', ['invite_code'])
    op.create_index('ix_users_invited_by_id', 'users', ['invited_by_id'])


def downgrade() -> None:
    op.drop_index('ix_users_invited_by_id', table_name='users')
    op.drop_index('ix_users_invite_code', table_name='users')
    op.drop_constraint('uq_users_invite_code', 'users', type_='unique')
    op.drop_constraint('fk_users_invited_by_id_users', 'users', type_='foreignkey')
    op.drop_column('users', 'invited_by_id')
    op.drop_column('users', 'invite_code')
