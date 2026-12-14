"""problems and problem_messages: the web app's Problems. On the website each
problem is its own chat (thread "web-<problem id>"); on WhatsApp, Wi files
turns under problems (problem_messages). Additive: two new empty tables;
nothing reads them until the code that uses them is deployed.

Revision ID: f7c2a9e4b1d8
Revises: e5b9d3f7a1c6
Create Date: 2026-12-14 23:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'f7c2a9e4b1d8'
down_revision: Union[str, None] = 'e5b9d3f7a1c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'problems',
        sa.Column('id', sa.UUID(as_uuid=True), primary_key=True),
        sa.Column('user_id', sa.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('channel', sa.String(length=10), nullable=False),
        sa.Column('title', sa.String(length=120), nullable=False),
        sa.Column('title_by_user', sa.Boolean(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('plan', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('last_message_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('solved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('understood', 'plan', 'in_progress', 'solved')", name='ck_problems_status'),
        sa.CheckConstraint("channel IN ('web', 'whatsapp')", name='ck_problems_channel'),
    )
    op.create_index('ix_problems_user_recent', 'problems', ['user_id', 'last_message_at'])
    op.create_table(
        'problem_messages',
        sa.Column('id', sa.UUID(as_uuid=True), primary_key=True),
        sa.Column('problem_id', sa.UUID(as_uuid=True), sa.ForeignKey('problems.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('message_id', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('user_id', 'message_id', name='uq_problem_messages_user_message'),
    )
    op.create_index('ix_problem_messages_problem', 'problem_messages', ['problem_id'])


def downgrade() -> None:
    op.drop_index('ix_problem_messages_problem', table_name='problem_messages')
    op.drop_table('problem_messages')
    op.drop_index('ix_problems_user_recent', table_name='problems')
    op.drop_table('problems')
