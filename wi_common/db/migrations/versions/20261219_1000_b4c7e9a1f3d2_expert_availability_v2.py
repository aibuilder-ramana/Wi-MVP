"""Expert availability redesign: hours per day, gap, book-ahead, pause, one-off
openings, alerts when a Google Calendar change touches a booked call, and the
call's event in the client's own Google Calendar.

Additive for existing rows: `windows` stays NULL (the single weekly range keeps
applying), gap 0, book-ahead 14 days, not paused.

Revision ID: b4c7e9a1f3d2
Revises: e2a7c9f1b4d6
Create Date: 2026-12-19 10:00:00.000000

"""
from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b4c7e9a1f3d2"
down_revision: str | None = "e2a7c9f1b4d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)


def _now() -> sa.Column:
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False)


def _expert(**kw: object) -> sa.Column:
    return sa.Column("expert_id", _UUID, sa.ForeignKey("experts.id", ondelete="CASCADE"), nullable=False, **kw)


def upgrade() -> None:
    table = "expert_availability"
    op.add_column(table, sa.Column("windows", postgresql.JSONB(), nullable=True))
    op.add_column(table, sa.Column("gap_minutes", sa.SmallInteger(), server_default=sa.text("0"), nullable=False))
    op.add_column(table, sa.Column("horizon_days", sa.SmallInteger(), server_default=sa.text("14"), nullable=False))
    op.add_column(table, sa.Column("paused", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.alter_column(table, "max_per_day", existing_type=sa.SmallInteger(), nullable=True)
    op.drop_constraint("ck_expert_availability_max_per_day", table, type_="check")
    op.create_check_constraint("ck_expert_availability_max_per_day", table,
                               "max_per_day IS NULL OR max_per_day BETWEEN 1 AND 10")
    op.drop_constraint("ck_expert_availability_min_notice", table, type_="check")
    op.create_check_constraint("ck_expert_availability_min_notice", table,
                               "min_notice_minutes IN (60, 120, 240, 720, 1440, 2880)")
    op.create_check_constraint("ck_expert_availability_gap", table, "gap_minutes BETWEEN 0 AND 120")
    op.create_check_constraint("ck_expert_availability_horizon", table, "horizon_days BETWEEN 1 AND 31")

    op.add_column("expert_consultations",
                  sa.Column("client_google_event_id", sa.String(1024), nullable=True))
    op.add_column("expert_consultations", sa.Column("title", sa.String(80), nullable=True))
    op.create_table(
        "expert_booking_jobs",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("consultation_id", _UUID,
                  sa.ForeignKey("expert_consultations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("attempts", sa.SmallInteger(), nullable=False),
        sa.Column("next_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result", sa.String(200), nullable=True),
        sa.Column("last_error", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('expert_event', 'client_event', 'meet_link', 'notify_client', 'notify_expert', "
                           "'delete_expert_event', 'delete_client_event')", name="ck_expert_booking_jobs_kind"),
        sa.CheckConstraint("status IN ('pending', 'running', 'done', 'skipped', 'failed')",
                           name="ck_expert_booking_jobs_status"),
    )
    op.create_index("uq_expert_booking_jobs_kind", "expert_booking_jobs", ["consultation_id", "kind"], unique=True)
    op.create_index("ix_expert_booking_jobs_due", "expert_booking_jobs", ["status", "next_at"])
    op.create_table(
        "expert_extra_openings",
        sa.Column("id", _UUID, primary_key=True),
        _expert(),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("start_minute", sa.SmallInteger(), nullable=False),
        sa.Column("end_minute", sa.SmallInteger(), nullable=False),
        _now(),
        sa.CheckConstraint("start_minute >= 0 AND start_minute < end_minute AND end_minute <= 1440",
                           name="ck_expert_extra_openings_range"),
    )
    op.create_index("ix_expert_extra_openings_expert_date", "expert_extra_openings", ["expert_id", "on_date"])
    op.create_table(
        "expert_calendar_alerts",
        sa.Column("id", _UUID, primary_key=True),
        _expert(),
        sa.Column("consultation_id", _UUID,
                  sa.ForeignKey("expert_consultations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("fingerprint", sa.String(120), nullable=False),
        _now(),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution", sa.String(16), nullable=True),
        sa.CheckConstraint("kind IN ('conflict', 'event_moved', 'event_deleted')",
                           name="ck_expert_calendar_alerts_kind"),
    )
    op.create_index("uq_expert_calendar_alerts_change", "expert_calendar_alerts",
                    ["consultation_id", "kind", "fingerprint"], unique=True)
    op.create_index("ix_expert_calendar_alerts_expert", "expert_calendar_alerts", ["expert_id", "resolved_at"])
    op.create_table(
        "expert_calendar_watches",
        _expert(primary_key=True),
        sa.Column("connection_id", _UUID,
                  sa.ForeignKey("google_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel_id", sa.String(64), nullable=False, unique=True),
        sa.Column("resource_id", sa.String(256), nullable=True),
        sa.Column("token", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        # No server defaults: TimestampMixin fills these.
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("expert_calendar_watches")
    op.drop_table("expert_calendar_alerts")
    op.drop_table("expert_extra_openings")
    op.drop_table("expert_booking_jobs")
    op.drop_column("expert_consultations", "title")
    op.drop_column("expert_consultations", "client_google_event_id")
    table = "expert_availability"
    op.drop_constraint("ck_expert_availability_horizon", table, type_="check")
    op.drop_constraint("ck_expert_availability_gap", table, type_="check")
    op.drop_constraint("ck_expert_availability_min_notice", table, type_="check")
    op.execute("UPDATE expert_availability SET min_notice_minutes = 120 WHERE min_notice_minutes < 120")
    op.execute("UPDATE expert_availability SET min_notice_minutes = 720 WHERE min_notice_minutes = 240")
    op.create_check_constraint("ck_expert_availability_min_notice", table,
                               "min_notice_minutes IN (120, 720, 1440, 2880)")
    op.execute("UPDATE expert_availability SET max_per_day = 10 WHERE max_per_day IS NULL")
    op.drop_constraint("ck_expert_availability_max_per_day", table, type_="check")
    op.create_check_constraint("ck_expert_availability_max_per_day", table, "max_per_day BETWEEN 1 AND 10")
    op.alter_column(table, "max_per_day", existing_type=sa.SmallInteger(), nullable=False)
    for column in ("paused", "horizon_days", "gap_minutes", "windows"):
        op.drop_column(table, column)
