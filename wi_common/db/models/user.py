"""The application's own identity - never Google's email, see GoogleConnection."""
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import UUID as SA_UUID
from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin
from .enums import UserStatus


class User(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "users"

    # Nullable: the onboarding flow now collects phone_number first and
    # creates the User row at that point, before Google has ever been
    # connected - email/name only get filled in once /auth/callback attaches
    # a GoogleConnection to that same row. Still unique when present
    # (Postgres treats multiple NULLs as distinct, so this doesn't collide).
    email: Mapped[str | None] = mapped_column(
        String(320), unique=True, nullable=True, index=True
    )
    # E.164 format (e.g. "+14155551234"), no "whatsapp:" prefix - that's a
    # Twilio wire-format detail stripped before this is ever read/written.
    # This is the first thing collected in onboarding (see wi_web_service's
    # POST /onboarding/start) and what wi_super_root's WhatsApp webhook
    # looks a user up by.
    phone_number: Mapped[str | None] = mapped_column(
        String(20), unique=True, nullable=True, index=True
    )
    # The primary Google account: Google's permanent id ("sub") of the
    # Google account this user signs in with (wi_web_service
    # auth/google_signin.py), primary for this one account only. `email` is
    # that account's address. The other Google accounts are the
    # GoogleConnection rows (Gmail and Calendar access); one of them can be
    # made primary from Connectors. NULL until Google is signed in with or
    # connected (wi_common.google.accounts.claim_primary).
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True, index=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # From Google's OIDC profile claim (see GoogleOAuthManager.IDENTITY_SCOPES)
    # - refreshed on every Google connect/reconnect, since there's no
    # user-editable UI for this the way there is for name.
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    hashed_password: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    status: Mapped[UserStatus] = mapped_column(
        default=UserStatus.ACTIVE, nullable=False
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Sign-out ends every session issued before this moment (session JWTs
    # are otherwise valid until they expire) - see web auth/session.py.
    sessions_revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # The iCloud address used to send/receive iMessage on the user's
    # behalf - distinct from `email` (the account's own identity email,
    # which may be a Gmail address entirely unrelated to iMessage).
    icloud_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    # Defaults to "whatsapp" - the only channel wi_super_root actually sends through.
    reply_channel: Mapped[str] = mapped_column(String(20), default="whatsapp", nullable=False)
    # Lightweight display preferences (theme, an "improve Wi with my data"
    # toggle, etc.) - a flexible JSONB bucket rather than one column per
    # toggle, so a new settings-page field doesn't need its own migration.
    preferences: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)

    # This user's own, permanent invite link/code - generated once at
    # signup (see wi_common.utils.phone.find_or_create_user_by_phone)
    # and reusable by any number of people, not single-use. Every account
    # has exactly one; there's no separate invites table because an
    # invitation *is* a user, not something a user creates.
    invite_code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False, index=True)
    # Whoever's invite_code this account signed up through - null for an
    # invite-less signup (see wi_web_service.auth.invites.resolve_inviter),
    # which open signup allows as long as the user cap isn't full.
    # ON DELETE SET NULL: if the inviter's account is later deleted, their
    # invitees stay - they just lose an attributed inviter.
    invited_by_id: Mapped[uuid.UUID | None] = mapped_column(
        SA_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True,
    )

    # Set once a real inbound WhatsApp message has verified this account's
    # WhatsApp identity (demo.getwi.app's "Connect your WhatsApp" step -
    # see wi_web_service/api/whatsapp_link.py and
    # wi_super_root/whatsapp/webhook.py's link-token handling). NULL
    # until then. Replaces a dedicated WhatsAppLinkCode table (2026-10-26)
    # - the code itself is now a stateless signed token
    # (wi_common.security.whatsapp_signing), so this is the one piece
    # of real state that can't be made stateless: the captured result,
    # needed later by a separate polling request.
    whatsapp_linked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # The user's LinkedIn profile, looked up from the link they shared
    # (wi_connectors.wi_linkedin.lookup_linkedin_profile) - one current
    # profile per user, overwritten on a new lookup. linkedin_profile holds
    # {name, headline, location, work_experience, education, skills,
    # summary} as JSON (see wi_connectors.wi_linkedin.schemas.LinkedInProfile);
    # all five are NULL when nothing is connected. Was its own table
    # (user_linkedin_profiles) until 2026-11-18.
    linkedin_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    linkedin_source: Mapped[str | None] = mapped_column(String(50), nullable=True)
    linkedin_profile: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    linkedin_raw_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    linkedin_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # The one time zone for this user (IANA name) and where it came from:
    # user | calendar | phone - see wi_common.utils.timezones. The agent,
    # reminders and the website all read it.
    timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timezone_source: Mapped[str | None] = mapped_column(String(16), nullable=True)

    # Where the user lives or is based: area, city and country only - never a
    # street, house or flat number (data minimisation). Set when the user
    # tells Wi (set_location tool, or their answer when Wi asks before a
    # local question); used for nearby doctors, schools, restaurants.
    # Only the area and city ever go into a web search.
    location_area: Mapped[str | None] = mapped_column(String(80), nullable=True)
    location_city: Mapped[str | None] = mapped_column(String(80), nullable=True)
    location_country: Mapped[str | None] = mapped_column(String(60), nullable=True)
    location_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def location_label(self) -> str | None:
        """e.g. "HSR Layout, Bangalore, India", or None when no city is known."""
        if not self.location_city:
            return None
        return ", ".join(p for p in (self.location_area, self.location_city, self.location_country) if p)

    def set_timezone(self, zone: str | None, source: str) -> bool:
        """Stores the zone unless a stronger source already set one. True if it changed."""
        from wi_common.utils.timezones import may_replace

        if not may_replace(self.timezone, self.timezone_source, zone, source):
            return False
        self.timezone, self.timezone_source = zone, source
        return True

    @property
    def has_linkedin(self) -> bool:
        return bool(self.linkedin_url)

    def set_linkedin(self, url: str, source: str, raw_snippet: str | None, profile: dict[str, Any]) -> None:
        self.linkedin_url = url
        self.linkedin_source = source
        self.linkedin_raw_snippet = raw_snippet
        self.linkedin_profile = profile
        self.linkedin_updated_at = func.now()

    def clear_linkedin(self) -> None:
        self.linkedin_url = self.linkedin_source = self.linkedin_raw_snippet = None
        self.linkedin_profile = None
        self.linkedin_updated_at = None
