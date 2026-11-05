"""add pending_agent_actions

Revision ID: 01d81b9c3e4d
Revises: f4a7c3d8e912
Create Date: 2026-10-17 01:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '01d81b9c3e4d'
down_revision: Union[str, None] = 'f4a7c3d8e912'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'pending_agent_actions',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('kind', sa.String(length=40), nullable=False),
        sa.Column('payload', postgresql.JSONB(), nullable=False),
        sa.Column(
            'status',
            sa.Enum('PENDING', 'EXECUTED', 'CANCELLED', 'EXPIRED', name='pendingactionstatus'),
            nullable=False,
        ),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('executed_result', postgresql.JSONB(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    )
    op.create_index(
        'ix_pending_agent_actions_user_id_status', 'pending_agent_actions', ['user_id', 'status']
    )


def downgrade() -> None:
    op.drop_index('ix_pending_agent_actions_user_id_status', table_name='pending_agent_actions')
    op.drop_table('pending_agent_actions')
    op.execute('DROP TYPE IF EXISTS pendingactionstatus')
