"""The application's own identity - never Google's email, see GoogleConnection."""
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import DateTime, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, UUIDMixin, TimestampMixin
from .enums import UserStatus


class User(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "users"

    # Nullable: the onboarding flow now collects phone_number first and
    # creates the User row at that point, before Google has ever been
    # connected - email/name only get filled in once /auth/callback attaches
    # a GoogleConnection to that same row. Still unique when present
    # (Postgres treats multiple NULLs as distinct, so this doesn't collide).
    email: Mapped[Optional[str]] = mapped_column(
        String(320), unique=True, nullable=True, index=True
    )
    # E.164 format (e.g. "+14155551234"), no "whatsapp:" prefix - that's a
    # Twilio wire-format detail stripped before this is ever read/written.
    # This is the first thing collected in onboarding (see wi_web_service's
    # POST /onboarding/start) and what wi_super_root's WhatsApp webhook
    # looks a user up by.
    phone_number: Mapped[Optional[str]] = mapped_column(
        String(20), unique=True, nullable=True, index=True
    )
    name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    hashed_password: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True
    )
    status: Mapped[UserStatus] = mapped_column(
        default=UserStatus.ACTIVE, nullable=False
    )
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # The iCloud address used to send/receive iMessage on the user's
    # behalf - distinct from `email` (the account's own identity email,
    # which may be a Gmail address entirely unrelated to iMessage).
    icloud_email: Mapped[Optional[str]] = mapped_column(String(320), nullable=True)
    # Distinct from `phone_number` (the sign-in number) - the mockup this
    # was built from is explicit that setting this "does not change your
    # sign-in number or add a sign-in method." Same E.164 shape.
    whatsapp_number: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # Which channel Wi replies on: "messages" or "whatsapp".
    reply_channel: Mapped[str] = mapped_column(String(20), default="messages", nullable=False)
    # Lightweight display preferences (theme, an "improve Wi with my data"
    # toggle, etc.) - a flexible JSONB bucket rather than one column per
    # toggle, so a new settings-page field doesn't need its own migration.
    preferences: Mapped[Dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
