"""email_triage: what to do about each received email (ids + decision only)

Written by the email triage consumer (wi_super_root/agent/triage). Holds no
email text, sender or subject - only Gmail ids, the decision
(ignore/notify/respond), an urgent flag and the receive time.

Revision ID: a8c4e2f6b1d9
Revises: f1b2c3d4e5a6
Create Date: 2026-11-15 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a8c4e2f6b1d9'
down_revision: Union[str, None] = 'f1b2c3d4e5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'email_triage',
        sa.Column('id', sa.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', sa.UUID(as_uuid=True), nullable=False),
        sa.Column('source_id', sa.UUID(as_uuid=True), nullable=False),
        sa.Column('message_id', sa.String(length=64), nullable=False),
        sa.Column('thread_id', sa.String(length=64), nullable=False, server_default=''),
        sa.Column('decision', sa.String(length=16), nullable=False),
        sa.Column('urgent', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('model', sa.String(length=64), nullable=False, server_default=''),
        sa.Column('prompt_version', sa.String(length=32), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'source_id', name='uq_email_triage_user_source'),
    )
    op.create_index('ix_email_triage_user_received', 'email_triage', ['user_id', 'received_at'])


def downgrade() -> None:
    op.drop_index('ix_email_triage_user_received', table_name='email_triage')
    op.drop_table('email_triage')
