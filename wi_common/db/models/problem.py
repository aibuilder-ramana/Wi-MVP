"""What the user brings to Wi - the web app's Problems.

    problems          one row per problem. On the website each problem is its
                      own chat (channel "web"): its conversation lives in the
                      LangGraph thread "web-<problem id>"
                      (wi_super_root/agent/memory/chat/threads.py). On
                      WhatsApp - one conversation - Wi files turns under
                      problems (channel "whatsapp", problem_messages).
                      Title (Wi's, or the user's own once they rename it),
                      status (understood -> plan -> in_progress -> solved),
                      the plan's steps, when it last moved.
    problem_messages  which WhatsApp messages belong to which problem, by
                      the message's id in the WhatsApp thread (not a foreign
                      key: messages age out after 30 days, the problem stays)

Removed with the user (FK cascade). No message text is stored here.
"""
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin

PROBLEM_STATUSES = ("understood", "plan", "in_progress", "solved")
PROBLEM_CHANNELS = ("web", "whatsapp")


class Problem(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "problems"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    channel: Mapped[str] = mapped_column(String(10), nullable=False, default="web")
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    # The user named it themselves: Wi never renames it after that.
    title_by_user: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="understood")
    # [{"text": "Walk 2 min every 30 min", "done": false}, ...]
    plan: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    last_message_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=func.now())
    solved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("status IN ('understood', 'plan', 'in_progress', 'solved')", name="ck_problems_status"),
        CheckConstraint("channel IN ('web', 'whatsapp')", name="ck_problems_channel"),
        Index("ix_problems_user_recent", "user_id", "last_message_at"),
    )


class ProblemMessage(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "problem_messages"

    problem_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("problems.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # The message's id in the WhatsApp thread (wi<epoch ms>-..., see agent/memory/chat/messages.py).
    message_id: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "message_id", name="uq_problem_messages_user_message"),
        Index("ix_problem_messages_problem", "problem_id"),
    )
