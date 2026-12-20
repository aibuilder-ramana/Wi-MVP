"""Who the user is, for the expert matcher (matching plan 2.3, owner 2026-12-20).

A few stored facts help the matcher choose among experts who already fit, or
see that a fitting-looking one doesn't (a founder's company tax vs a salaried
person's return). It is deliberately small:

    work        LinkedIn headline, and the current title and company (only a
                job that hasn't ended; the owner allows employer names)
    lives in    city and country - never where a tax or legal matter belongs
    language    the user's reply-language preference, if they set one

Never the name, contact details, LinkedIn link, memories, education, goals or
imported summaries. Read only and never raises: a failed read means no
context, and the matcher works as before. Context is supporting
information, never evidence that an expert fits (suggest.py's prompt).
"""
import logging
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import User, UserPreference

logger = logging.getLogger("wi_common.experts.user_context")

FIELD_CHARS = 120
LANGUAGE_KEY = "language"
# How LinkedIn data says a job hasn't ended: "2021 - Present", "2023-now", "current", "ongoing".
_CURRENT = re.compile(r"\b(present|current|now|ongoing)\b", re.IGNORECASE)


@dataclass(frozen=True)
class UserMatchContext:
    work: str | None = None
    current_role: str | None = None
    lives_in: str | None = None
    language: str | None = None

    def fields(self) -> list[str]:
        """Which fields are known, by name only: what may be logged."""
        return [name for name in ("work", "current_role", "lives_in", "language") if getattr(self, name)]

    def text(self) -> str:
        """For the prompt, one labelled fact per line; "" when nothing is known."""
        lines = []
        if self.work:
            lines.append(f"Work (LinkedIn headline): {self.work}")
        if self.current_role:
            lines.append(f"Current role (LinkedIn): {self.current_role}")
        if self.lives_in:
            lines.append(f"Lives in (profile): {self.lives_in}")
        if self.language:
            lines.append(f"Language preference: {self.language}")
        return "\n".join(lines)


def _clip(value: Any) -> str | None:
    text = " ".join(str(value).split()) if value else ""
    return text[:FIELD_CHARS] or None


def _current_role(linkedin: dict[str, Any]) -> str | None:
    """The first job that hasn't ended, as "title at company" (FIELD_CHARS in
    all); None when unsure."""
    for job in linkedin.get("work_experience") or []:
        if isinstance(job, dict) and _CURRENT.search(str(job.get("dates") or "")):
            title, company = _clip(job.get("title")), _clip(job.get("company"))
            return _clip(f"{title} at {company}" if title and company else title or company)
    return None


def from_user(user: User, language: str | None = None) -> UserMatchContext:
    linkedin = user.linkedin_profile if isinstance(user.linkedin_profile, dict) else {}
    lives_in = ", ".join(p for p in (user.location_city, user.location_country) if p) or None
    return UserMatchContext(work=_clip(linkedin.get("headline")), current_role=_current_role(linkedin),
                            lives_in=_clip(lives_in), language=_clip(language))


async def load(session: AsyncSession, user: User) -> UserMatchContext:
    """The signed-in user's context. Never raises."""
    try:
        language = (await session.execute(select(UserPreference.text).where(
            UserPreference.user_id == user.id, UserPreference.key == LANGUAGE_KEY).limit(1))).scalars().first()
        return from_user(user, language)
    except Exception:  # noqa: BLE001 - less context, never a failed match
        logger.warning("could not read the user's match context", exc_info=True)
        return UserMatchContext()
