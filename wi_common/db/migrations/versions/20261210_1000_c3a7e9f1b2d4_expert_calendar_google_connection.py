"""expert calendar google connection

Revision ID: c3a7e9f1b2d4
Revises: 1a2ce471e409
Create Date: 2026-12-10 10:00:00.000000

The one Google account an expert connected from Wi Experts for Calendar
(G01). It points at a GoogleConnection row; NULL means Calendar does not use
Google. ON DELETE SET NULL: deleting the connection leaves the expert
working without it. Reviewed by hand; nothing existing is altered.
"""
from typing import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3a7e9f1b2d4"
down_revision: str | None = "1a2ce471e409"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("experts", sa.Column("calendar_google_connection_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_experts_calendar_google_connection_id",
        "experts", "google_connections",
        ["calendar_google_connection_id"], ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_experts_calendar_google_connection_id", "experts", type_="foreignkey")
    op.drop_column("experts", "calendar_google_connection_id")
