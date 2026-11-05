"""One row per user's looked-up LinkedIn profile (wi_linkedin.
lookup_linkedin_profile's result, persisted) - re-fetched and
overwritten in place on a later lookup, not a history log, same
one-row-per-user shape as NudgePreference. user_id is the primary key
directly (no separate uuid id column) for the same reason: there is
never more than one current profile per user to look up by anything
else.

profile_data holds the whole extracted result as one key-value JSON
blob (wi_connectors.wi_linkedin.schemas.LinkedInProfile.model_dump(), minus
linkedin_url/source/raw_snippet which get their own columns) rather than
a column per field - this schema already lives in wi_connectors.wi_linkedin.schemas
and can change shape freely without a migration here.
"""
import uuid
from typing import Optional

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin


class UserLinkedInProfile(Base, TimestampMixin):
    __tablename__ = "user_linkedin_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    linkedin_url: Mapped[str] = mapped_column(String(512), nullable=False)
    # wi_connectors.wi_linkedin.schemas.LinkedInProfile.source - "llm_search_v2" today.
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    # {name, headline, location, work_experience, education, skills, summary}
    # - see wi_connectors.wi_linkedin.schemas.LinkedInProfile for the exact current shape.
    profile_data: Mapped[dict] = mapped_column(default=dict, nullable=False)
    raw_snippet: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
