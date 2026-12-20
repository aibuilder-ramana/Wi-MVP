"""Card attribution and booking idempotency (owner, 2026-12-20):
expert_suggestions.held_message_id, expert_consultations.suggestion_id and
booking_key (unique per user when set).

Three nullable columns and one partial unique index on an empty column; no
existing row read or changed.

Revision ID: c5e9a2d4f7b3
Revises: a8d3f5b7c9e1
Create Date: 2026-12-20 10:00:00.000000

"""
from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c5e9a2d4f7b3"
down_revision: str | None = "a8d3f5b7c9e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.add_column("expert_suggestions", sa.Column("held_message_id", _UUID, nullable=True))
    op.create_foreign_key("fk_expert_suggestions_held_message", "expert_suggestions", "expert_chat_messages",
                          ["held_message_id"], ["id"], ondelete="SET NULL")
    op.add_column("expert_consultations", sa.Column("suggestion_id", _UUID, nullable=True))
    op.create_foreign_key("fk_expert_consultations_suggestion", "expert_consultations", "expert_suggestions",
                          ["suggestion_id"], ["id"], ondelete="SET NULL")
    op.add_column("expert_consultations", sa.Column("booking_key", sa.String(length=64), nullable=True))
    op.create_index("uq_expert_consultations_user_booking_key", "expert_consultations", ["user_id", "booking_key"],
                    unique=True, postgresql_where=sa.text("booking_key IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("uq_expert_consultations_user_booking_key", table_name="expert_consultations")
    op.drop_column("expert_consultations", "booking_key")
    op.drop_constraint("fk_expert_consultations_suggestion", "expert_consultations", type_="foreignkey")
    op.drop_column("expert_consultations", "suggestion_id")
    op.drop_constraint("fk_expert_suggestions_held_message", "expert_suggestions", type_="foreignkey")
    op.drop_column("expert_suggestions", "held_message_id")
