"""The expert's Calendar: when they take consultations, their days off and the
consultations themselves (D29/D30).

    experts ──1:1── expert_availability   one weekly range, one time zone
    experts ──< expert_time_off           date ranges with no consultations
    experts ──< expert_consultations >── users
                    └── expert_chats       SET NULL if the chat is deleted

`expert_consultations` is the real booking record behind Calendar: the source
of "next", the agenda, "Needs you" and the consultation page. The old
`expert_chats.booked_simulated_at` stays for chats created before the flag;
it is not the source of truth once Calendar is on. Everything cascades from
experts.id and users.id, so account deletion needs no extra code. The
`google_event_id` column is created here for the Google Calendar block (C),
which adds the connection on experts in its own migration.
"""
import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    func,
)
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin
from .expert import CURRENCIES, _one_of

# Bitmask Monday = 1, Tuesday = 2 … Sunday = 64.
WEEKDAY_MASK_MAX = 127
CONSULTATION_STATUSES = ("booked", "canceled")
CANCELED_BY = ("expert", "user")


class ExpertAvailability(Base, TimestampMixin):
    """The expert's weekly availability: one range shared by the selected days.

    Minutes are wall-clock minutes from local midnight in `timezone` (the
    expert's zone when they saved it), so the range follows the clock across
    DST. One row per expert: saving replaces it.
    """
    __tablename__ = "expert_availability"

    expert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experts.id", ondelete="CASCADE"), primary_key=True,
    )
    weekdays: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    start_minute: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # 1440 = midnight at the end of the day.
    end_minute: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    max_per_day: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    min_notice_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        CheckConstraint(f"weekdays BETWEEN 1 AND {WEEKDAY_MASK_MAX}", name="ck_expert_availability_weekdays"),
        CheckConstraint(
            "start_minute >= 0 AND start_minute < end_minute AND end_minute <= 1440",
            name="ck_expert_availability_range",
        ),
        CheckConstraint(
            "start_minute % 30 = 0 AND end_minute % 30 = 0",
            name="ck_expert_availability_step",
        ),
        CheckConstraint("max_per_day BETWEEN 1 AND 10", name="ck_expert_availability_max_per_day"),
        CheckConstraint(
            "min_notice_minutes IN (120, 720, 1440, 2880)", name="ck_expert_availability_min_notice",
        ),
    )


class ExpertTimeOff(Base, UUIDMixin):
    """A date range with no consultations ("Dec 24 – Jan 2"). Inclusive on both ends."""
    __tablename__ = "expert_time_off"

    expert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experts.id", ondelete="CASCADE"), nullable=False,
    )
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()"), nullable=False,
    )

    __table_args__ = (
        CheckConstraint("starts_on <= ends_on", name="ck_expert_time_off_range"),
        Index("ix_expert_time_off_expert_starts", "expert_id", "starts_on"),
    )


class ExpertConsultation(Base, UUIDMixin, TimestampMixin):
    """One 1:1 consultation booked through Wi. `ends_at` is derived from the
    start and the duration; the unique partial index is the second barrier
    against two bookings at the same start (the API locks the expert first)."""
    __tablename__ = "expert_consultations"

    expert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experts.id", ondelete="CASCADE"), nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
    )
    # The chat it was booked from; the consultation survives the chat.
    chat_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("expert_chats.id", ondelete="SET NULL"), nullable=True,
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # A copy of the offering at booking time.
    price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="booked", nullable=False)
    # v0: every consultation is simulated (D9/D22).
    simulated: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sql_text("true"), nullable=False)
    seen_by_expert_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    canceled_by: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # The proposal it came from: the `slots` message and the picked option.
    slots_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("expert_chat_messages.id", ondelete="SET NULL"), nullable=True,
    )
    option_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # The event in the expert's Google Calendar (block C); created here so the
    # table is not migrated twice.
    google_event_id: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # Its Google Meet link (D37), from the same event; NULL without Google.
    meet_url: Mapped[str | None] = mapped_column(String(300), nullable=True)

    __table_args__ = (
        CheckConstraint(_one_of("status", CONSULTATION_STATUSES), name="ck_expert_consultations_status"),
        CheckConstraint(
            "canceled_by IS NULL OR " + _one_of("canceled_by", CANCELED_BY),
            name="ck_expert_consultations_canceled_by",
        ),
        CheckConstraint(
            "ends_at = starts_at + (duration_minutes * interval '1 minute')",
            name="ck_expert_consultations_window",
        ),
        CheckConstraint("duration_minutes BETWEEN 10 AND 240", name="ck_expert_consultations_duration"),
        CheckConstraint("price_minor > 0", name="ck_expert_consultations_price"),
        CheckConstraint(_one_of("currency", CURRENCIES), name="ck_expert_consultations_currency"),
        Index("ix_expert_consultations_expert_starts", "expert_id", "starts_at"),
        # Only one live booking per start; a canceled one does not block it.
        Index(
            "uq_expert_consultations_booked_start", "expert_id", "starts_at",
            unique=True, postgresql_where=sql_text("status = 'booked'"),
        ),
    )
