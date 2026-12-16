"""experts.onboarding: the expert sign-up's own steps (onboarding v3: city,
name confirmed, CV skipped, links found and kept). Additive: one nullable
JSONB column; no row read or changed.

Revision ID: c4e6a8b0d2f1
Revises: b7e1d4a9c2f3
Create Date: 2026-12-16 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'c4e6a8b0d2f1'
down_revision: Union[str, None] = 'b7e1d4a9c2f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('experts', sa.Column('onboarding', postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column('experts', 'onboarding')
