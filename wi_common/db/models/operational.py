"""Operational/audit records: WhatsApp query attempts, Wi Expert cards and
LLM spend.

None of these are source data or graph data - they're what makes the
system's own behavior durable and auditable: QueryEvent is
the record of one WhatsApp question-and-answer attempt (see
wi_super_root.whatsapp.turns's _answer_via_agent) - which step it got to,
how long it took, and why it failed, for the internal monitoring
dashboard in wi_web_service.
"""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin


class QueryEvent(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "query_events"

    # Nullable - a message from an unlinked phone number never resolves to
    # a User row, but is still worth recording (someone tried to use Wi and
    # couldn't).
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    phone_number: Mapped[str] = mapped_column(String(20), nullable=False)
    question_preview: Mapped[str] = mapped_column(String(200), nullable=False)
    # "SUCCESS" / "NOT_LINKED" / "FAILED" - see wi_super_root.whatsapp.turns._answer_via_agent.
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_query_events_user_id", "user_id"),
        Index("ix_query_events_status", "status"),
        Index("ix_query_events_created_at", "created_at"),
    )


class ExpertRecommendation(Base, TimestampMixin):
    """One Wi Expert card sent on WhatsApp (demo). The card's "See their
    answer" link is /expert/{token} on wi-web-service, which reads this row
    to show the expert, why they were recommended and their digital twin's
    answer to the question, and records the mock payment that unlocks
    talking to them.

    token is the primary key and the only thing in the link: 22 random
    url-safe characters, so the page needs no sign-in (it is opened from
    WhatsApp) and cannot be guessed. Rows expire after 24 hours and are
    removed with the user (FK cascade).
    """
    __tablename__ = "expert_recommendations"

    token: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expert_id: Mapped[str] = mapped_column(String(64), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # The expert Wi generated for this question (wi_common.experts.generated),
    # as JSON. None for the older rows that point at the fixed pool.
    expert_profile: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LLMDailySpend(Base):
    """Estimated LLM/embedding spend per UTC day, across every service.
    Written and read by llm_gateway/budget.py (raw SQL, so the gateway
    doesn't depend on these models), which refuses new calls once today's
    total reaches LLM_DAILY_BUDGET_USD."""
    __tablename__ = "llm_daily_spend"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(18, 10), nullable=False, default=0)
    calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LLMUsageDaily(Base):
    """LLM/embedding usage per UTC day, user, feature and model - the
    per-user breakdown behind llm_daily_spend's total. Written by
    llm_gateway/budget.py in the same statement as llm_daily_spend (raw
    SQL), read by Grafana. user_id is NULL for work no user triggered;
    the unique index treats NULLs as equal so those rows aggregate too.
    Rows go with the user on account deletion (ON DELETE CASCADE)."""
    __tablename__ = "llm_usage"
    __table_args__ = (
        Index(
            "uq_llm_usage_day_user_feature_model", "day", "user_id", "feature", "model",
            unique=True, postgresql_nulls_not_distinct=True,
        ),
        Index("ix_llm_usage_user_id_day", "user_id", "day"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    feature: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(18, 10), nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
