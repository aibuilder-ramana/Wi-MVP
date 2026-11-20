"""drop email_triage: table has had no writers or readers since the
triage feature was removed (commit 6c95574) - see
wi_common/db/models/email_triage.py's docstring before it was deleted.

Revision ID: f9c3b8a1e6d2
Revises: e4b7c1a9d2f3
Create Date: 2026-11-20 17:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f9c3b8a1e6d2'
down_revision: Union[str, None] = 'e4b7c1a9d2f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index('ix_email_triage_user_received', table_name='email_triage')
    op.drop_table('email_triage')


def downgrade() -> None:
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
