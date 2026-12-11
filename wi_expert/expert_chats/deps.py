"""Shared FastAPI dependencies of the chat routers."""
from fastapi import HTTPException

from ..config import get_settings


def require_chats_enabled() -> None:
    """EXPERT_CHATS_ENABLED off: every chat route is a plain 404, as if the
    feature did not exist."""
    if not get_settings().app.expert_chats_enabled:
        raise HTTPException(status_code=404, detail="Not Found")
