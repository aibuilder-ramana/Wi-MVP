"""Shared by the tools that call Jev."""
from ..config import get_settings
from ..providers import JevProvider, Provider

# Offline work can wait longer than a live request.
EVALUATION_TIMEOUT_SECONDS = 15.0


def live_provider() -> Provider:
    settings = get_settings()
    if not settings.jev_api_key:
        raise SystemExit("JEV_API_KEY is not set: this tool calls Jev")
    return JevProvider(settings.jev_api_key, settings.jev_base_url, EVALUATION_TIMEOUT_SECONDS)
