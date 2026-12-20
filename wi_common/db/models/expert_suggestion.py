"""expert_suggestions: the expert Wi's website chat showed under one answer
(wi_expert/expert_chats/suggest.py), kept so the card is still there after a
reload. Keyed by the answer's digest (wi_common.security.gate.answer_digest),
never its text. Removed with the user or the expert (FK cascade)."""
import uuid

from sqlalchemy import Float, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin


class ExpertSuggestion(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "expert_suggestions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experts.id", ondelete="CASCADE"), nullable=False)
    answer_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    # One short line, second person: why this expert fits the question.
    reason: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    # The matcher's fit (0-1) for this expert; null for cards before 2026-12-19.
    fit_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    # The question this card holds in the expert chat (status "held"), so booking
    # from this card replaces only it (owner, 2026-12-20); null for older cards.
    held_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("expert_chat_messages.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (
        UniqueConstraint("user_id", "answer_digest", name="uq_expert_suggestions_user_answer"),
        Index("ix_expert_suggestions_user_created", "user_id", "created_at"),
    )
