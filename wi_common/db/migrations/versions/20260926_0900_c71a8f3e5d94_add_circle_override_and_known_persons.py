"""add circle_override and known_person_ids to expertise_persons

Revision ID: c71a8f3e5d94
Revises: 4eee420ad572
Create Date: 2026-09-26 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c71a8f3e5d94'
down_revision: Union[str, None] = '4eee420ad572'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'expertise_persons',
        sa.Column('circle_override', sa.String(length=32), nullable=True),
    )
    op.add_column(
        'expertise_persons',
        sa.Column(
            'known_person_ids', postgresql.JSONB(),
            nullable=False, server_default='[]',
        ),
    )
    op.alter_column('expertise_persons', 'known_person_ids', server_default=None)


def downgrade() -> None:
    op.drop_column('expertise_persons', 'known_person_ids')
    op.drop_column('expertise_persons', 'circle_override')
