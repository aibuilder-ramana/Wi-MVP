"""LinkedIn URL normalization, shared since S01 (moved from
wi_web_service/api/workspace.py). Keeps the same regex the workspace and
the expert onboarding used."""
import re

_LINKEDIN_URL_RE = re.compile(
    r"(?:https?://)?(?:[a-z]{2}\.)?(?:www\.)?(?:linkedin\.com/\S+|lnkd\.in/\S+)", re.IGNORECASE,
)


def normalize_linkedin_url(raw: str) -> str | None:
    match = _LINKEDIN_URL_RE.search(raw)
    if not match:
        return None
    matched = match.group(0)
    return matched if matched.lower().startswith("http") else f"https://{matched}"


__all__ = ["normalize_linkedin_url"]
