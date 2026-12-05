"""Helpers for the expert taxonomy (wi_common.db.models.expert)."""
import re


def slug(text: str) -> str:
    """Lowercase snake_case, as the backend stores new domains and
    expertises: the same new expertise named twice lands on one row."""
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:64]
