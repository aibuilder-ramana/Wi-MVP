"""expert_photos: the photo an expert uploads for their public page.

One new empty table; no existing row read or changed.

Revision ID: f3a9c1e7d2b5
Revises: b4c7e9a1f3d2
Create Date: 2026-12-19 22:00:00.000000

"""
from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f3a9c1e7d2b5"
down_revision: str | None = "b4c7e9a1f3d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "expert_photos",
        sa.Column("expert_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("content_type", sa.String(length=64), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["expert_id"], ["experts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("expert_id"),
    )


def downgrade() -> None:
    op.drop_table("expert_photos")
