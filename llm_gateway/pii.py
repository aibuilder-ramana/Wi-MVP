"""Masks personal data in logs and telemetry (CASA / ASVS logging requirements).

Email addresses keep their domain (`***@acme.com`), phone numbers keep their
last 4 digits (`+********2536`). Values of keys that are personal data by
name (phone_number, email, ...) are masked whatever their shape. UUIDs and
other ids are left alone - they are how a log line is traced.

Query strings are cut from every URL and request path in the text
(`/auth/callback?<redacted>`): they carry OAuth codes, state tokens and
search terms, and request lines (uvicorn's access log, httpx) include them.

So is the last path segment of /expert/... share links, and of the old
/connect/whatsapp/<token> shape (connect links
now carry their token in the #fragment, which never reaches a server):
a log line or trace must never hold a usable link (CASA 2.1.1, 6.5.1).
The same for the short chat links /c/<token> (wi_web_service expert chats)
and the WhatsApp sign-in links /l/<token>, which sign a user in.
"""
import re
from typing import Any

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})")
# "+91..." and its URL-encoded form "%2B91..." (phone numbers in request paths).
_PHONE = re.compile(r"(?:(?<![\w/])\+|%2[Bb])\d[\d \-]{6,16}(\d{4})\b")
_WA_ID = re.compile(r"\b(whatsapp:)?\+?\d{7,11}(\d{4})\b(?![\-:])")
# A URL (scheme://host/path) or an absolute path at a word boundary, then "?query".
_QUERY = re.compile(r"((?:\b[a-zA-Z][a-zA-Z0-9+.\-]*://|(?<![\w/.:?=&%-])/)[^\s?#\"'<>]*)\?[^\s#\"'<>]+")
QUERY_REDACTED = "?<redacted>"
# Paths whose last segment is a bearer token.
_PATH_TOKEN = re.compile(r"(/(?:connect/whatsapp|expert)/)[^\s/?#\"'<>]+")
# /c/<token>: only a token-shaped segment (16+ URL-safe characters), so an
# unrelated "/c/" in text is left alone.
_CHAT_LINK_TOKEN = re.compile(r"(/c/)[A-Za-z0-9_\-]{16,}")
# /l/<token>: the WhatsApp sign-in link (wi_web_service auth/link_signin.py), Fernet-shaped.
_SIGNIN_LINK_TOKEN = re.compile(r"(/l/)[A-Za-z0-9_\-=]{16,}")
PATH_TOKEN_REDACTED = "<redacted>"  # noqa: S105 - a placeholder, not a secret
PII_KEYS = frozenset({
    "phone", "phone_number", "from_number", "to_number", "wa_id", "email", "google_email",
    "email_address", "emailaddress", "sender", "recipients", "name", "icloud_email",
})


def mask_text(text: str) -> str:
    text = _QUERY.sub(lambda m: m.group(1) + QUERY_REDACTED, text)
    text = _PATH_TOKEN.sub(lambda m: m.group(1) + PATH_TOKEN_REDACTED, text)
    text = _CHAT_LINK_TOKEN.sub(lambda m: m.group(1) + PATH_TOKEN_REDACTED, text)
    text = _SIGNIN_LINK_TOKEN.sub(lambda m: m.group(1) + PATH_TOKEN_REDACTED, text)
    text = _EMAIL.sub(lambda m: f"***@{m.group(1)}", text)
    return _PHONE.sub(lambda m: f"+********{m.group(1)}", text)


def _mask_value(value: Any) -> Any:
    if isinstance(value, str):
        masked = mask_text(value)
        return _WA_ID.sub(lambda m: f"********{m.group(2)}", masked)
    return value


def mask_fields(payload: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in payload.items():
        if key.lower() in PII_KEYS and value:
            out[key] = _mask_value(str(value)) if key.lower() not in ("name", "sender", "recipients") else "***"
        elif isinstance(value, str):
            out[key] = mask_text(value)
        else:
            out[key] = value
    return out
