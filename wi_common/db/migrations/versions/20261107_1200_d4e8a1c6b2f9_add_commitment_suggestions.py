"""add commitment columns to deadline_suggestions and suggestion_preferences

Nudges Phase 2.b (commitments the user made in sent email) - see
wi_common/db/models/nudge.py. Additive only: new columns with defaults
(existing rows become category 'deadline') and one new table.

Run this BEFORE deploying the nudges worker with the commitments code.

Revision ID: d4e8a1c6b2f9
Revises: b7d3f1a9c2e4
Create Date: 2026-11-07 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd4e8a1c6b2f9'
down_revision: Union[str, None] = 'b7d3f1a9c2e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('deadline_suggestions', sa.Column('category', sa.String(length=12), nullable=False, server_default='deadline'))
    op.add_column('deadline_suggestions', sa.Column('counterparty_display', sa.String(length=320), nullable=True))
    op.add_column('deadline_suggestions', sa.Column('counterparty_address', sa.String(length=320), nullable=True))
    op.add_column('deadline_suggestions', sa.Column('due_expression', sa.Text(), nullable=True))
    op.add_column('deadline_suggestions', sa.Column('subject', sa.String(length=300), nullable=True))
    op.add_column('deadline_suggestions', sa.Column('date_assumption', sa.String(length=120), nullable=True))
    op.add_column('deadline_suggestions', sa.Column('sensitive', sa.Boolean(), nullable=False, server_default='false'))
    op.create_index(
        'ix_deadline_suggestions_user_cat_thread', 'deadline_suggestions', ['user_id', 'category', 'gmail_thread_id'],
    )
    op.create_table(
        'suggestion_preferences',
        sa.Column('user_id', sa.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('category', sa.String(length=12), nullable=False),
        sa.Column('disclosed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('suppressed_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('user_id', 'category'),
    )


def downgrade() -> None:
    op.drop_table('suggestion_preferences')
    op.drop_index('ix_deadline_suggestions_user_cat_thread', table_name='deadline_suggestions')
    for column in ('sensitive', 'subject', 'date_assumption', 'due_expression', 'counterparty_address', 'counterparty_display', 'category'):
        op.drop_column('deadline_suggestions', column)
