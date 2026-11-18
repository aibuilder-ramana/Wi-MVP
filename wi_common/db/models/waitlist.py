"""Pre-signup capture: someone tried to log in without a valid invite (see
wi_web_service.auth.invites) and left an email so Wi can reach out once
they're let in. Deliberately separate from User - a waitlist entry never
becomes a User row automatically; inviting them is still a manual/invite-
link step like any other signup.
"""
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin


class WaitlistEntry(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "waitlist_entries"

    # Unique so resubmitting (e.g. trying a different email) updates the
    # same row instead of piling up duplicates for one phone number.
    phone_number: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
