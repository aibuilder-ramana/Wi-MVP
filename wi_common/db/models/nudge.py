"""Nudges (typed reminders) - see docs/NUDGES_PHASE1_DESIGN.md.

A `Nudge` is the series (title, kind, recurrence); each time it is due
there is one `NudgeOccurrence`, which is what buttons, snoozes and the
delivery worker operate on. State columns are plain strings (values from
the str-enums below) rather than native Postgres enums so adding a state
never needs an enum-type migration.
"""
import enum
import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from .user import User


class NudgeKind(str, enum.Enum):
    TODO = "todo"      # ends with Done
    EVENT = "event"    # ends with Got it (acknowledgment, never completion)
    TASK = "task"      # at the time, Wi DOES what the title asks (runs the agent) and sends the answer


class NudgeState(str, enum.Enum):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    ENDED = "ENDED"    # cancelled, or recurrence finished


class OccurrenceState(str, enum.Enum):
    SCHEDULED = "SCHEDULED"
    OPEN = "OPEN"
    SNOOZED = "SNOOZED"
    PAUSED = "PAUSED"
    DONE = "DONE"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    CANCELLED = "CANCELLED"
    MISSED = "MISSED"


class NudgePreference(Base, TimestampMixin):
    __tablename__ = "nudge_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # Proactive-send consent. No reminder is delivered before opted_in_at
    # is set; opted_out_at (a "stop messaging me") blocks every proactive
    # send without deleting any reminder.
    opted_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The time zone is NOT stored here: there is one, users.timezone. The
    # timezone / timezone_source properties below read and write it through
    # the user row, so reminders follow a change made on the website or in
    # WhatsApp. Sources: user | calendar | phone.
    user: Mapped["User"] = relationship(lazy="joined")

    @property
    def timezone(self) -> str | None:
        return self.user.timezone if self.user is not None else None

    @timezone.setter
    def timezone(self, value: str | None) -> None:
        if self.user is not None:
            self.user.timezone = value

    @property
    def timezone_source(self) -> str | None:
        return self.user.timezone_source if self.user is not None else None

    @timezone_source.setter
    def timezone_source(self, value: str | None) -> None:
        if self.user is not None:
            self.user.timezone_source = value
    privacy_mode: Mapped[str] = mapped_column(String(10), default="detailed", nullable=False)
    # Start of the 24h WhatsApp customer-service window; free-form sends
    # are only allowed inside it, templates outside.
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Nudge(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "nudges"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(String(8), default=NudgeKind.TODO.value, nullable=False)
    # {"freq": "daily|weekly|monthly", "interval": 1, "byday": [0-6], "month_day": 1-31,
    #  "month_end": "last_day|skip"}; null for a one-time nudge.
    recurrence: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # IANA zone the wall-clock time is anchored to.
    tz: Mapped[str] = mapped_column(String(64), nullable=False)
    privacy_mode: Mapped[str | None] = mapped_column(String(10), nullable=True)
    state: Mapped[str] = mapped_column(String(10), default=NudgeState.ACTIVE.value, nullable=False)
    series_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    source: Mapped[str] = mapped_column(String(16), default="typed", nullable=False)

    __table_args__ = (
        Index("ix_nudges_user_id_state", "user_id", "state"),
    )


class NudgeOccurrence(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "nudge_occurrences"

    nudge_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("nudges.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # The due instant (UTC) and the wall-clock time it was derived from.
    # due_at never changes on snooze - that is what "snooze preserves the
    # due date" means; next_fire_at is when to notify next.
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    due_local: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    next_fire_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    state: Mapped[str] = mapped_column(String(14), default=OccurrenceState.SCHEDULED.value, nullable=False)
    not_delivered: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    not_delivered_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    disclosed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fire_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    previous_state: Mapped[str | None] = mapped_column(String(14), nullable=True)
    undo_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by: Mapped[str | None] = mapped_column(String(16), nullable=True)
    closed_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    claimed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Which Google Cloud Task fires next_fire_at: "<version>-<unix seconds>",
    # the suffix of its task name (wi_nudges.cloud_tasks). NULL until one is
    # made; the reconcile job creates any task this does not match.
    cloud_task_key: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        UniqueConstraint("nudge_id", "due_at", name="uq_nudge_occurrence_due"),
        Index("ix_nudge_occurrences_user_id_state", "user_id", "state"),
        Index("ix_nudge_occurrences_nudge_id", "nudge_id"),
        Index(
            "ix_nudge_occurrences_next_fire_at", "next_fire_at",
            postgresql_where=text("next_fire_at IS NOT NULL"),
        ),
    )


class NudgeOperation(Base, UUIDMixin):
    """Idempotency record: the same inbound message (or tap) applying the
    same command twice - a webhook retry, a restart mid-processing -
    returns the stored result instead of acting again. Written in the
    same transaction as the effect it guards.
    """
    __tablename__ = "nudge_operations"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    inbound_message_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    command_key: Mapped[str] = mapped_column(String(64), nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "user_id", "inbound_message_id", "operation_kind", "command_key",
            name="uq_nudge_operation_key",
        ),
    )


class NudgeDeliveryAttempt(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "nudge_delivery_attempts"

    occurrence_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("nudge_occurrences.id", ondelete="CASCADE"), nullable=False
    )
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    channel: Mapped[str] = mapped_column(String(12), nullable=False)       # session | template
    template_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # CLAIMED -> SENDING -> SENT | REJECTED | UNKNOWN, or ABANDONED when a
    # crashed claim is reaped before any send started.
    state: Mapped[str] = mapped_column(String(12), nullable=False)
    wamid: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    error_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    retryable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Delivery status from Meta's status webhooks - monotonic:
    # sent < delivered < read; failed is terminal unless already delivered.
    wa_status: Mapped[str | None] = mapped_column(String(12), nullable=True)
    wa_status_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_nudge_delivery_attempts_occurrence_id", "occurrence_id"),
    )


class NudgeAuditEvent(Base, UUIDMixin):
    """Append-only trail of every state change. Ids and states only -
    never reminder text."""
    __tablename__ = "nudge_audit_events"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    nudge_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    occurrence_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    event: Mapped[str] = mapped_column(String(32), nullable=False)
    actor: Mapped[str] = mapped_column(String(12), nullable=False)          # user | worker | system
    before_state: Mapped[str | None] = mapped_column(String(14), nullable=True)
    after_state: Mapped[str | None] = mapped_column(String(14), nullable=True)
    detail: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )

    __table_args__ = (
        Index("ix_nudge_audit_events_occurrence_id", "occurrence_id"),
        Index("ix_nudge_audit_events_user_id_created_at", "user_id", "created_at"),
    )


class NudgeListSnapshot(Base, UUIDMixin):
    """What a numbered list ("cancel 3") or an Ask Wi tap ("move it to
    5pm") refers to. kind is "list" or "focus"; items carry the
    occurrence version at display time so a changed item is detected as
    stale instead of acted on.
    """
    __tablename__ = "nudge_list_snapshots"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    items: Mapped[list[dict[str, Any]]] = mapped_column(nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )

    __table_args__ = (
        Index("ix_nudge_list_snapshots_user_id_created_at", "user_id", "created_at"),
    )


class NudgeRuntimeFlag(Base):
    """Operational overrides read by the worker every poll - e.g.
    delivery_paused - so an incident pause takes effect in seconds
    without a redeploy."""
    __tablename__ = "nudge_runtime_flags"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    bool_value: Mapped[bool] = mapped_column(Boolean, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class NudgeStatusEvent(Base, UUIDMixin):
    """A delivery-status event worth not losing - today only `failed` ones,
    which are what make a reminder "not delivered" and get it disclosed.
    Stored before it is applied, so a database blip or the status arriving
    before the worker has committed the message id (it can) is not a lost
    event: the worker's sweep applies every unapplied row once its attempt
    exists. delivered/read are cosmetic and are not stored."""
    __tablename__ = "nudge_status_events"

    wamid: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("wamid", "status", name="uq_nudge_status_event"),
        Index(
            "ix_nudge_status_events_unapplied", "received_at",
            postgresql_where=text("applied_at IS NULL"),
        ),
    )


class SuggestionStatus(str, enum.Enum):
    PENDING = "PENDING"          # found, waiting to be asked
    OPEN = "OPEN"                # a question may be in front of the user
    ACCEPTED = "ACCEPTED"
    DECLINED = "DECLINED"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"
    SUPPRESSED = "SUPPRESSED"    # duplicate; kept for audit and metrics


class SuggestionDelivery(str, enum.Enum):
    NOT_SENT = "NOT_SENT"
    SENDING = "SENDING"          # committed before Meta is called
    SENT = "SENT"
    UNKNOWN = "UNKNOWN"          # outcome not known - never resent
    FAILED = "FAILED"


class DeadlineSuggestion(Base, UUIDMixin, TimestampMixin):
    """A due date Wi found in a just-ingested email, and the one question
    it asks the user about it ("want a reminder?"). Nudges Phase 2.a.
    Holds the short supporting quote and sender for the Details reply,
    never the email body.
    """
    __tablename__ = "deadline_suggestions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )

    # identity and provenance
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    gmail_thread_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    email_received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sender_domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender_display: Mapped[str | None] = mapped_column(String(320), nullable=True)
    extractor_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confidence: Mapped[str | None] = mapped_column(String(8), nullable=True)

    # what was found
    kind: Mapped[str | None] = mapped_column(String(8), nullable=True)           # payment | other
    action: Mapped[str | None] = mapped_column(Text, nullable=True)
    amount_text: Mapped[str | None] = mapped_column(String(64), nullable=True)
    amount_norm: Mapped[str | None] = mapped_column(String(32), nullable=True)
    account_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    deadline_key: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Nudges Phase 2.b: the same queue also holds promises the user made in SENT mail.
    # category: deadline | commitment. For a commitment, the counterparty is who the
    # promise was made TO (sender_* keeps meaning "who sent the mail I received"), and
    # due_expression is the user's own words the date was resolved from.
    category: Mapped[str] = mapped_column(String(12), default="deadline", server_default="deadline", nullable=False)
    counterparty_display: Mapped[str | None] = mapped_column(String(320), nullable=True)
    counterparty_address: Mapped[str | None] = mapped_column(String(320), nullable=True)
    due_expression: Mapped[str | None] = mapped_column(Text, nullable=True)
    subject: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # The approximate phrase that was read as a fixed day ("this week" -> Friday); the question says so.
    date_assumption: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Show the generic (lock-screen safe) wording: set for money or health text.
    sensitive: Mapped[bool] = mapped_column(default=False, server_default="false", nullable=False)

    # lifecycle
    status: Mapped[str] = mapped_column(String(12), default=SuggestionStatus.PENDING.value, nullable=False)
    suppressed_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    tz: Mapped[str | None] = mapped_column(String(64), nullable=True)
    remind_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pending_action_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    nudge_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)

    # delivery
    delivery_state: Mapped[str] = mapped_column(String(10), default=SuggestionDelivery.NOT_SENT.value, nullable=False)
    claimed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    wamid: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    # Meta's delivery status for the question, monotonic: sent < delivered < read.
    # A later `failed` never overrides delivered/read.
    wa_status: Mapped[str | None] = mapped_column(String(12), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "source_id", name="uq_deadline_suggestion_source"),
        Index("ix_deadline_suggestions_nudge", "nudge_id"),
        Index("ix_deadline_suggestions_status_created", "status", "created_at"),
        Index("ix_deadline_suggestions_user_sender_due", "user_id", "sender_domain", "due_date"),
        Index("ix_deadline_suggestions_user_cat_thread", "user_id", "category", "gmail_thread_id"),
    )


class SuggestionPreference(Base):
    """Per-user, per-category suggestion settings (Phase 2.b): the user's
    "don't suggest again" and the one-time note that Wi reads sent mail."""
    __tablename__ = "suggestion_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    category: Mapped[str] = mapped_column(String(12), primary_key=True)
    disclosed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suppressed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DeadlineIntakeStat(Base):
    """A per-day count of what became of each email the deadline handler
    looked at (no_keywords, no_deadline, rejected:..., extract_failed:...,
    stored, ...). The suggestion rows only cover what was found; this is the
    funnel, so false negatives and model failures can be measured. Counts
    only - never any email content."""
    __tablename__ = "deadline_intake_stats"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    outcome: Mapped[str] = mapped_column(String(64), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
