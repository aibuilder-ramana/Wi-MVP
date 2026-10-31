"""Typed outcomes for a Graph API send - the checked send path used by
callers that must tell "Meta refused this" apart from "we don't know
whether Meta got it" (the Nudges delivery worker). The older send_*
methods keep returning Optional[str] for the callers that only need a
wamid or a falsy value.
"""
from dataclasses import dataclass
from typing import Optional, Union


@dataclass(frozen=True)
class Sent:
    wamid: str


@dataclass(frozen=True)
class Rejected:
    """Meta (or our own config) definitively refused or never sent this -
    safe to retry if `retryable`, never delivered either way."""
    http_status: Optional[int]
    code: str
    message: str
    retryable: bool


@dataclass(frozen=True)
class Unknown:
    """The request may or may not have reached Meta (read timeout,
    connection reset after the body was written). Never resend blindly."""
    reason: str


SendResult = Union[Sent, Rejected, Unknown]

# Graph API error codes that are transient by Meta's own definition (rate
# limits, temporary service errors). Anything else on a 4xx is treated as
# permanent. Extend from real failures observed in production.
TRANSIENT_ERROR_CODES = frozenset({1, 2, 4, 17, 32, 613, 130429, 131016, 131056})
