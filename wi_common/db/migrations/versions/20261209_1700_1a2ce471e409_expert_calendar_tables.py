"""expert calendar tables

Revision ID: 1a2ce471e409
Revises: c4152aa8d89f
Create Date: 2026-12-09 17:00:00.000000

The three tables Calendar owns (N03): the expert's weekly availability, their
days off and the consultations themselves. Reviewed by hand; nothing existing
is altered, so the code running today is unaffected while the flag is off.
"""
from typing import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "1a2ce471e409"
down_revision: str | None = "c4152aa8d89f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "expert_availability",
        sa.Column("expert_id", sa.UUID(), nullable=False),
        sa.Column("weekdays", sa.SmallInteger(), nullable=False),
        sa.Column("start_minute", sa.SmallInteger(), nullable=False),
        sa.Column("end_minute", sa.SmallInteger(), nullable=False),
        sa.Column("max_per_day", sa.SmallInteger(), nullable=False),
        sa.Column("min_notice_minutes", sa.Integer(), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "weekdays BETWEEN 1 AND 127", name="ck_expert_availability_weekdays",
        ),
        sa.CheckConstraint(
            "start_minute >= 0 AND start_minute < end_minute AND end_minute <= 1440",
            name="ck_expert_availability_range",
        ),
        sa.CheckConstraint(
            "start_minute % 30 = 0 AND end_minute % 30 = 0", name="ck_expert_availability_step",
        ),
        sa.CheckConstraint(
            "max_per_day BETWEEN 1 AND 10", name="ck_expert_availability_max_per_day",
        ),
        sa.CheckConstraint(
            "min_notice_minutes IN (120, 720, 1440, 2880)", name="ck_expert_availability_min_notice",
        ),
        sa.ForeignKeyConstraint(["expert_id"], ["experts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("expert_id"),
    )
    op.create_table(
        "expert_time_off",
        sa.Column("expert_id", sa.UUID(), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("starts_on <= ends_on", name="ck_expert_time_off_range"),
        sa.ForeignKeyConstraint(["expert_id"], ["experts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_expert_time_off_expert_starts", "expert_time_off", ["expert_id", "starts_on"], unique=False)
    op.create_table(
        "expert_consultations",
        sa.Column("expert_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("chat_id", sa.UUID(), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("price_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("simulated", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("seen_by_expert_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("canceled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("canceled_by", sa.String(length=10), nullable=True),
        sa.Column("slots_message_id", sa.UUID(), nullable=True),
        sa.Column("option_id", sa.String(length=20), nullable=True),
        sa.Column("google_event_id", sa.String(length=1024), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('booked', 'canceled')", name="ck_expert_consultations_status",
        ),
        sa.CheckConstraint(
            "canceled_by IS NULL OR canceled_by IN ('expert', 'user')",
            name="ck_expert_consultations_canceled_by",
        ),
        sa.CheckConstraint(
            "ends_at = starts_at + (duration_minutes * interval '1 minute')",
            name="ck_expert_consultations_window",
        ),
        sa.CheckConstraint(
            "duration_minutes BETWEEN 10 AND 240", name="ck_expert_consultations_duration",
        ),
        sa.CheckConstraint("price_minor > 0", name="ck_expert_consultations_price"),
        sa.CheckConstraint(
            "currency IN ('INR', 'USD')", name="ck_expert_consultations_currency",
        ),
        sa.ForeignKeyConstraint(["chat_id"], ["expert_chats.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["expert_id"], ["experts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["slots_message_id"], ["expert_chat_messages.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_expert_consultations_expert_starts", "expert_consultations", ["expert_id", "starts_at"], unique=False,
    )
    op.create_index(
        "uq_expert_consultations_booked_start", "expert_consultations", ["expert_id", "starts_at"],
        unique=True, postgresql_where=sa.text("status = 'booked'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_expert_consultations_booked_start", table_name="expert_consultations",
        postgresql_where=sa.text("status = 'booked'"),
    )
    op.drop_index("ix_expert_consultations_expert_starts", table_name="expert_consultations")
    op.drop_table("expert_consultations")
    op.drop_index("ix_expert_time_off_expert_starts", table_name="expert_time_off")
    op.drop_table("expert_time_off")
    op.drop_table("expert_availability")
