"""expert_suggestions: the expert card shown under an answer in the website
chat, kept by the answer's digest so it survives a reload
(wi_expert/expert_chats/suggest.py). Additive: one new empty table; nothing
reads it until the code that uses it is deployed.

Revision ID: e5b9d3f7a1c6
Revises: c3a7e9f1b2d4
Create Date: 2026-12-14 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e5b9d3f7a1c6'
down_revision: Union[str, None] = 'c3a7e9f1b2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'expert_suggestions',
        sa.Column('id', sa.UUID(as_uuid=True), primary_key=True),
        sa.Column('user_id', sa.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('expert_id', sa.UUID(as_uuid=True), sa.ForeignKey('experts.id', ondelete='CASCADE'), nullable=False),
        sa.Column('answer_digest', sa.String(length=64), nullable=False),
        sa.Column('reason', sa.String(length=300), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('user_id', 'answer_digest', name='uq_expert_suggestions_user_answer'),
    )
    op.create_index('ix_expert_suggestions_user_created', 'expert_suggestions', ['user_id', 'created_at'])


def downgrade() -> None:
    op.drop_index('ix_expert_suggestions_user_created', table_name='expert_suggestions')
    op.drop_table('expert_suggestions')
