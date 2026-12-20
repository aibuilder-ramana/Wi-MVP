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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin
from .expert import CURRENCIES, _one_of

# Bitmask Monday = 1, Tuesday = 2 … Sunday = 64.
WEEKDAY_MASK_MAX = 127
CONSULTATION_STATUSES = ("booked", "canceled")
CANCELED_BY = ("expert", "user")


class ExpertAvailability(Base, TimestampMixin):
    """The expert's weekly availability.

    `windows` (the redesigned screen) holds each weekday's own ranges; when it
    is NULL the single range in weekdays/start_minute/end_minute applies to
    every selected day. With `windows` set, those three columns keep the
    envelope of it, so code from before the column still reads something sane.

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
    # NULL = no daily limit.
    max_per_day: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    min_notice_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    # Seven lists (Monday first) of [start_minute, end_minute] pairs; NULL = the single range above.
    windows: Mapped[list[list[list[int]]] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    gap_minutes: Mapped[int] = mapped_column(SmallInteger, default=0, server_default=sql_text("0"), nullable=False)
    horizon_days: Mapped[int] = mapped_column(SmallInteger, default=14, server_default=sql_text("14"), nullable=False)
    paused: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sql_text("false"), nullable=False)

    __table_args__ = (
        CheckConstraint("gap_minutes BETWEEN 0 AND 120", name="ck_expert_availability_gap"),
        CheckConstraint("horizon_days BETWEEN 1 AND 31", name="ck_expert_availability_horizon"),
        CheckConstraint(f"weekdays BETWEEN 1 AND {WEEKDAY_MASK_MAX}", name="ck_expert_availability_weekdays"),
        CheckConstraint(
            "start_minute >= 0 AND start_minute < end_minute AND end_minute <= 1440",
            name="ck_expert_availability_range",
        ),
        CheckConstraint(
            "start_minute % 30 = 0 AND end_minute % 30 = 0",
            name="ck_expert_availability_step",
        ),
        CheckConstraint("max_per_day IS NULL OR max_per_day BETWEEN 1 AND 10", name="ck_expert_availability_max_per_day"),
        CheckConstraint(
            "min_notice_minutes IN (60, 120, 240, 720, 1440, 2880)", name="ck_expert_availability_min_notice",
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


class ExpertExtraOpening(Base, UUIDMixin):
    """A one-off window on one date, on top of the weekly hours ("open Saturday 9 to 12")."""
    __tablename__ = "expert_extra_openings"

    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experts.id", ondelete="CASCADE"), nullable=False)
    on_date: Mapped[date] = mapped_column(Date, nullable=False)
    start_minute: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    end_minute: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()"), nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "start_minute >= 0 AND start_minute < end_minute AND end_minute <= 1440",
            name="ck_expert_extra_openings_range",
        ),
        Index("ix_expert_extra_openings_expert_date", "expert_id", "on_date"),
    )


ALERT_KINDS = ("conflict", "event_moved", "event_deleted")


class ExpertCalendarAlert(Base, UUIDMixin):
    """A change the expert made in Google Calendar that touches a booked call.
    `fingerprint` identifies the change, so the same one is raised once."""
    __tablename__ = "expert_calendar_alerts"

    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experts.id", ondelete="CASCADE"), nullable=False)
    consultation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("expert_consultations.id", ondelete="CASCADE"), nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()"), nullable=False,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution: Mapped[str | None] = mapped_column(String(16), nullable=True)

    __table_args__ = (
        CheckConstraint(_one_of("kind", ALERT_KINDS), name="ck_expert_calendar_alerts_kind"),
        Index("uq_expert_calendar_alerts_change", "consultation_id", "kind", "fingerprint", unique=True),
        Index("ix_expert_calendar_alerts_expert", "expert_id", "resolved_at"),
    )


class ExpertCalendarWatch(Base, TimestampMixin):
    """The Google push channel on the expert's one calendar (events.watch)."""
    __tablename__ = "expert_calendar_watches"

    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experts.id", ondelete="CASCADE"), primary_key=True)
    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("google_connections.id", ondelete="CASCADE"), nullable=False,
    )
    channel_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    resource_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    token: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


BOOKING_JOB_KINDS = ("expert_event", "client_event", "meet_link", "notify_client", "notify_expert",
                     "delete_expert_event", "delete_client_event")
BOOKING_JOB_STATUSES = ("pending", "running", "done", "skipped", "failed")


class ExpertBookingJob(Base, UUIDMixin, TimestampMixin):
    """One step after a booking or a cancel (a calendar event, the Meet link, a
    WhatsApp notice), kept until it is done so a restart loses nothing. One row
    per call and kind: running a step twice can't make a second event or send a
    second message (wi_expert/expert_calendar/jobs.py)."""
    __tablename__ = "expert_booking_jobs"

    consultation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("expert_consultations.id", ondelete="CASCADE"), nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="pending", nullable=False)
    attempts: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)
    next_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # What it made or why it stopped: an event id, "delivered", "not delivered", "no calendar".
    result: Mapped[str | None] = mapped_column(String(200), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(200), nullable=True)

    __table_args__ = (
        CheckConstraint(_one_of("kind", BOOKING_JOB_KINDS), name="ck_expert_booking_jobs_kind"),
        CheckConstraint(_one_of("status", BOOKING_JOB_STATUSES), name="ck_expert_booking_jobs_status"),
        Index("uq_expert_booking_jobs_kind", "consultation_id", "kind", unique=True),
        Index("ix_expert_booking_jobs_due", "status", "next_at"),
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
    # The calendar events' header (at most six words, written once by the model);
    # "" = none fit, so the subject is the name alone; NULL = not written yet.
    title: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # The same call in the client's own Google Calendar, when they connected one.
    client_google_event_id: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # Its Google Meet link (D37), from the same event; NULL without Google.
    meet_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Booked from Wi's expert card (the booking sheet): which card, so "Booked" and
    # the outcome report count it exactly once (owner, 2026-12-20).
    suggestion_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("expert_suggestions.id", ondelete="SET NULL"), nullable=True)
    # The sheet's key for one booking attempt: a retried request returns this
    # booking instead of making another (unique per user).
    booking_key: Mapped[str | None] = mapped_column(String(64), nullable=True)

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
        Index("uq_expert_consultations_user_booking_key", "user_id", "booking_key", unique=True,
              postgresql_where=sql_text("booking_key IS NOT NULL")),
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
