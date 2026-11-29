"""user_memories: what Wi remembers about each user - profile, directives and
facts (docs/MEMORY_DESIGN.md, phase P1). Additive: a new table only, nothing
reads it until the code that uses it is deployed.

Revision ID: d5f1a3c7e9b2
Revises: b8e2f4a6c1d3
Create Date: 2026-11-29 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'd5f1a3c7e9b2'
down_revision: Union[str, None] = 'b8e2f4a6c1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'user_memories',
        sa.Column('id', sa.UUID(as_uuid=True), primary_key=True),
        sa.Column('user_id', sa.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('text', sa.String(length=300), nullable=False),
        sa.Column('key', sa.String(length=80), nullable=True),
        sa.Column('importance', sa.SmallInteger(), nullable=False),
        sa.Column('triggers', sa.String(length=300), nullable=True),
        sa.Column('source', sa.String(length=20), nullable=False),
        sa.Column('valid_from', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('valid_to', sa.DateTime(timezone=True), nullable=True),
        sa.Column('superseded_by', sa.UUID(as_uuid=True), sa.ForeignKey('user_memories.id', ondelete='SET NULL'),
                  nullable=True),
        sa.Column('last_recalled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('recall_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('search', postgresql.TSVECTOR(),
                  sa.Computed("to_tsvector('english'::regconfig, text || ' ' || coalesce(triggers, ''))",
                              persisted=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('profile', 'directive', 'fact')", name='ck_user_memories_kind'),
    )
    op.create_index('ix_user_memories_user_active', 'user_memories', ['user_id', 'kind'],
                    postgresql_where=sa.text('valid_to IS NULL'))
    op.create_index('ix_user_memories_search', 'user_memories', ['search'], postgresql_using='gin')


def downgrade() -> None:
    op.drop_index('ix_user_memories_search', table_name='user_memories')
    op.drop_index('ix_user_memories_user_active', table_name='user_memories')
    op.drop_table('user_memories')
