"""Compatibility re-export (S01): the Google connection flow now lives in
wi_common.google.connections so the expert server can use it too. Existing
callers and tests keep importing this module.
"""
from wi_common.google.connections import (  # noqa: F401 - re-exported for old callers
    AVAILABLE_SOURCES,
    build_authorization_url,
    complete_connection,
    encryption,
    generate_state,
    oauth_manager,
)

__all__ = [
    "AVAILABLE_SOURCES",
    "build_authorization_url",
    "complete_connection",
    "encryption",
    "generate_state",
    "oauth_manager",
]
