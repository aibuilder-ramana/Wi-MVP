"""expert_suggestions.fit_score: the matcher's fit (0-1) for the expert shown.

One nullable column; no existing row read or changed.

Revision ID: a8d3f5b7c9e1
Revises: f3a9c1e7d2b5
Create Date: 2026-12-19 23:00:00.000000

"""
from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a8d3f5b7c9e1"
down_revision: str | None = "f3a9c1e7d2b5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("expert_suggestions", sa.Column("fit_score", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("expert_suggestions", "fit_score")
