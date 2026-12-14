"""Drafted write actions (send email, create calendar event) awaiting the
user's explicit confirmation before the real Gmail/Calendar API call
happens - see docs/agent/LANGGRAPH_AGENT_PLAN.md.

Persisted to Postgres rather than kept in-memory (contrast with
wi_super_root/meta/webhook.py's _PENDING_GROUPS, a deliberately short-
lived in-memory handoff) because a drafted action is a user-facing
promise ("I've drafted this, reply yes to send") that may be acted on
much later than the same process's lifetime - losing it silently on a
routine deploy would mean a "yes" reply does nothing or errors.
"""
import enum
import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin


class PendingActionStatus(str, enum.Enum):
    PENDING = "PENDING"
    EXECUTED = "EXECUTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class PendingAgentAction(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "pending_agent_actions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # "send_email" | "create_event" - kept per-tool distinct (not a shared
    # generic "write_action") so confirm_send_email/confirm_create_event
    # each only ever look up their own kind, never accidentally confirming
    # the other tool's pending action.
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    status: Mapped[PendingActionStatus] = mapped_column(
        default=PendingActionStatus.PENDING, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    executed_result: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)

    __table_args__ = (
        Index("ix_pending_agent_actions_user_id_status", "user_id", "status"),
    )
