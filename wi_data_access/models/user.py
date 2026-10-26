"""The application's own identity - never Google's email, see GoogleConnection."""
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import DateTime, ForeignKey, String, UUID as SA_UUID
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
    # From Google's OIDC profile claim (see GoogleOAuthManager.IDENTITY_SCOPES)
    # - refreshed on every Google connect/reconnect, since there's no
    # user-editable UI for this the way there is for name.
    avatar_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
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
    # Defaults to "whatsapp" - the only channel wi_super_root actually sends through.
    reply_channel: Mapped[str] = mapped_column(String(20), default="whatsapp", nullable=False)
    # Lightweight display preferences (theme, an "improve Wi with my data"
    # toggle, etc.) - a flexible JSONB bucket rather than one column per
    # toggle, so a new settings-page field doesn't need its own migration.
    preferences: Mapped[Dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)

    # This user's own, permanent invite link/code - generated once at
    # signup (see wi_data_access.utils.phone.find_or_create_user_by_phone)
    # and reusable by any number of people, not single-use. Every account
    # has exactly one; there's no separate invites table because an
    # invitation *is* a user, not something a user creates.
    invite_code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False, index=True)
    # Whoever's invite_code this account signed up through - null for an
    # invite-less signup (see wi_web_service.auth.invites.resolve_inviter),
    # which open signup allows as long as the user cap isn't full.
    # ON DELETE SET NULL: if the inviter's account is later deleted, their
    # invitees stay - they just lose an attributed inviter.
    invited_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        SA_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True,
    )

    # NULL once onboarding is complete, or for any user who never went
    # through WhatsApp-first onboarding at all (e.g. a website/OTP
    # signup) - find_or_create_user_by_phone never sets this itself,
    # since it's shared with the OTP /auth/otp/verify flow, which has no
    # onboarding conversation of its own. Set/advanced only by
    # wi_super_root/agent/onboarding.py. The actual source of truth for
    # "is onboarding done" is has_connected_google(), not this column -
    # see pipeline.py's onboarding-continuation branch - this only
    # decides which onboarding sub-prompt to show while someone is
    # genuinely still mid-flow. Plain string, not a Postgres enum, so a
    # future step value needs no migration.
    onboarding_step: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)

    # Set once a real inbound WhatsApp message has verified this account's
    # WhatsApp identity (demo.getwi.app's "Connect your WhatsApp" step -
    # see wi_web_service/api/whatsapp_link.py and
    # wi_super_root/agent/meta_webhook.py's link-token handling). NULL
    # until then. Replaces a dedicated WhatsAppLinkCode table (2026-10-26)
    # - the code itself is now a stateless signed token
    # (wi_data_access.utils.whatsapp_signing), so this is the one piece
    # of real state that can't be made stateless: the captured result,
    # needed later by a separate polling request.
    whatsapp_linked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
