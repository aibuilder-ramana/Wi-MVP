"""One row per user's looked-up LinkedIn profile (wi_linkedin.
lookup_linkedin_profile's result, persisted) - re-fetched and
overwritten in place on a later lookup, not a history log, same
one-row-per-user shape as NudgePreference. user_id is the primary key
directly (no separate uuid id column) for the same reason: there is
never more than one current profile per user to look up by anything
else.
"""
import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin


class UserLinkedInProfile(Base, TimestampMixin):
    __tablename__ = "user_linkedin_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    linkedin_url: Mapped[str] = mapped_column(String(512), nullable=False)
    name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    headline: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    location: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # Each a list of small dicts ({company,title,dates} / {school,degree,dates})
    # - JSONB via the list->JSONB mapping in base.Base.type_annotation_map,
    # same convention as GmailMessage.recipients used to use.
    work_experience: Mapped[list] = mapped_column(default=list, nullable=False)
    education: Mapped[list] = mapped_column(default=list, nullable=False)
    skills: Mapped[list] = mapped_column(default=list, nullable=False)
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # wi_linkedin.schemas.LinkedInProfile.source - "llm_search_v2" today.
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    raw_snippet: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
