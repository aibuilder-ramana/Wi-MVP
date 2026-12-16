"""Verifying a WhatsApp number by a message the person sends (expert
sign-up, owner 2026-12-16): the website shows a short ref, WhatsApp opens
with "Hi Wi! Ref 7K4M-2QXD" typed, and the message proves the number it
came from (wi_common/whatsapp_verify.py).

Short-lived: a row lives VERIFY_MINUTES and is deleted once used or
expired. The two secrets (the starting browser's cookie, the resume link
sent back on WhatsApp) are stored only as SHA-256 hashes; the numbers are
kept in the clear for those minutes because signing in needs them.
"""
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin

VERIFY_STATUSES = ("pending", "verified", "mismatch")


class WhatsAppVerification(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "whatsapp_verifications"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'verified', 'mismatch')", name="ck_whatsapp_verifications_status"),
    )

    ref: Mapped[str] = mapped_column(String(9), nullable=False, unique=True)
    purpose: Mapped[str] = mapped_column(String(16), nullable=False, default="expert")
    phone_number: Mapped[str] = mapped_column(String(20), nullable=False)          # as entered, E.164
    browser_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    from_number: Mapped[str | None] = mapped_column(String(20), nullable=True)      # who actually sent it
    resume_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
