"""add query_event shadow_tool_decision

Revision ID: f3a9c1b2d4e6
Revises: 0a666e2a705d
Create Date: 2026-10-21 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f3a9c1b2d4e6'
down_revision: Union[str, None] = '0a666e2a705d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'query_events',
        sa.Column('shadow_tool_decision', sa.String(length=100), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('query_events', 'shadow_tool_decision')
