"""Public expert handles and their one browser URL convention.

The database stores the bare handle (``ramana-satyavarapu``).  ``@`` belongs
only to the browser route (``/@ramana-satyavarapu``, at the site root).  Every writer,
uses this module so reserved names, UUID
ambiguity and collision suffixes cannot drift apart.
"""
from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Iterator

MAX_BASE_LENGTH = 60
MAX_HANDLE_LENGTH = 80

RESERVED_HANDLES = frozenset({
    # Brand
    "wi", "askwi", "getwi", "official", "verified",
    # Administration
    "admin", "administrator", "system", "staff", "team",
    # Support
    "support", "help", "contact", "security",
    # Legal
    "privacy", "legal", "terms",
    # Authentication
    "auth", "login", "logout", "signup",
    # Application
    "profile", "settings", "dashboard", "onboarding", "me",
    # Expert functionality
    "expert", "experts", "calendar", "availability", "bookings", "book", "prices", "twin",
    # Communication
    "chat", "chats", "notifications",
    # Infrastructure
    "api", "static", "assets", "public", "p",
    # Payments
    "billing",
})

HANDLE_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def base_handle(first: str | None, last: str | None) -> str:
    """The stable candidate base made from a name; ASCII ``expert`` if empty."""
    text = unicodedata.normalize("NFKD", f"{first or ''} {last or ''}").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:MAX_BASE_LENGTH].strip("-") or "expert"


def is_uuid_shaped(value: str) -> bool:
    """UUIDs, including 32 hexadecimal characters, are API addresses, never handles."""
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def is_valid_handle(value: str) -> bool:
    """Whether ``value`` is a canonical bare handle that may be assigned."""
    return (
        value == value.lower()
        and len(value) <= MAX_HANDLE_LENGTH
        and HANDLE_RE.fullmatch(value) is not None
        and value not in RESERVED_HANDLES
        and not is_uuid_shaped(value)
    )


def handle_candidates(base: str) -> Iterator[str]:
    """``base``, then ``base-2``, ``base-3``... (owner, 2026-12-19: readable, the
    convention already in production). Reserved and UUID-shaped candidates are
    skipped; the base is shortened only when the suffix needs the room."""
    normalized = base.lower()
    if HANDLE_RE.fullmatch(normalized) is None:
        raise ValueError(f"invalid handle base: {base!r}")
    if is_valid_handle(normalized):
        yield normalized
    for number in range(2, 10_000):
        suffix = f"-{number}"
        stem = normalized[:MAX_HANDLE_LENGTH - len(suffix)].rstrip("-")
        candidate = f"{stem}{suffix}"
        if is_valid_handle(candidate):
            yield candidate


def public_profile_path(handle: str) -> str:
    """The only browser path for an assigned bare handle."""
    normalized = handle.lower()
    if not is_valid_handle(normalized):
        raise ValueError(f"invalid public expert handle: {handle!r}")
    return f"/@{normalized}"


def handle_from_route_segment(segment: str) -> str | None:
    """The bare handle from exactly one ``@handle`` path segment; one trailing
    slash is accepted (some apps add it), nothing more."""
    if segment.endswith("/"):
        segment = segment[:-1]
    if not segment.startswith("@") or segment.startswith("@@") or "/" in segment:
        return None
    handle = segment[1:].lower()
    return handle if is_valid_handle(handle) else None

