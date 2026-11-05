"""Durable inbound-webhook dedupe - replaces meta_webhook.py's in-memory
_already_processed, which was lost on every restart and only correct for a
single replica (a redelivered "remind me tomorrow" after a deploy would
have created a second reminder).
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class InboundMessage(Base):
    __tablename__ = "inbound_messages"

    wamid: Mapped[str] = mapped_column(String(128), primary_key=True)
    from_number: Mapped[str] = mapped_column(String(32), nullable=False)
    # RECEIVED -> DONE, or FAILED when the handler raised. A FAILED row is
    # reprocessed at once on a redelivery, and a RECEIVED row older than the
    # reclaim window is too (the previous attempt crashed mid-way); effects
    # stay single because they are guarded by their own idempotency keys.
    status: Mapped[str] = mapped_column(String(10), default="RECEIVED", nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    done_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_inbound_messages_received_at", "received_at"),
    )
