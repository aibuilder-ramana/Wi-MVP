"""add topic_links

Revision ID: a3f8d61c9e42
Revises: 9e2c7b41a5d3
Create Date: 2026-09-25 07:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3f8d61c9e42'
down_revision: Union[str, None] = '9e2c7b41a5d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'topic_links',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('connection_id', sa.UUID(), nullable=False),
        sa.Column('raw_item_id', sa.String(length=255), nullable=False),
        sa.Column('connector_type', sa.String(length=20), nullable=False),
        sa.Column('topic', sa.String(length=255), nullable=False),
        sa.Column('category', sa.String(length=64), nullable=False),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['connection_id'], ['google_connections.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('connection_id', 'raw_item_id', 'topic', name='uq_connection_raw_item_topic'),
    )
    op.create_index('ix_topic_links_user_category', 'topic_links', ['user_id', 'category'])
    op.create_index('ix_topic_links_user_topic', 'topic_links', ['user_id', 'topic'])
    op.create_index('ix_topic_links_raw_item', 'topic_links', ['connection_id', 'raw_item_id'])


def downgrade() -> None:
    op.drop_index('ix_topic_links_raw_item', table_name='topic_links')
    op.drop_index('ix_topic_links_user_topic', table_name='topic_links')
    op.drop_index('ix_topic_links_user_category', table_name='topic_links')
    op.drop_table('topic_links')
