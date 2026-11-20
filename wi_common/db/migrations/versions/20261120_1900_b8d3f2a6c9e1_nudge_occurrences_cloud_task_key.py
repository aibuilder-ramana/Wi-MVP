"""nudge_occurrences.cloud_task_key: which Cloud Task fires the occurrence

Nullable, no default, nothing back-filled: existing rows get their task from
the reconcile job (wi_nudges.scheduling.reconcile). Additive only - code
without it never reads the column, so it is safe to apply before the deploy.

Revision ID: b8d3f2a6c9e1
Revises: f9c3b8a1e6d2
Create Date: 2026-11-20 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b8d3f2a6c9e1'
down_revision: Union[str, None] = 'f9c3b8a1e6d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('nudge_occurrences', sa.Column('cloud_task_key', sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column('nudge_occurrences', 'cloud_task_key')
