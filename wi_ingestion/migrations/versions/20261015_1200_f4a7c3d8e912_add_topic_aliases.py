"""add topic_aliases

Revision ID: f4a7c3d8e912
Revises: 0a666e2a705d
Create Date: 2026-10-15 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f4a7c3d8e912'
down_revision: Union[str, None] = '0a666e2a705d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'topic_aliases',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('canonical_topic', sa.String(length=255), nullable=False),
        sa.Column('alias', sa.String(length=255), nullable=False),
        sa.Column('created_by', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('user_id', 'alias', name='uq_user_alias'),
    )
    op.create_index('ix_topic_aliases_user_canonical', 'topic_aliases', ['user_id', 'canonical_topic'])


def downgrade() -> None:
    op.drop_index('ix_topic_aliases_user_canonical', table_name='topic_aliases')
    op.drop_table('topic_aliases')
