"""Retries a single Google API call with exponential backoff on
rate-limit/quota/transient errors, and paces calls to stay under a
connector's configured rate_limit_per_minute.

googleapiclient's generated methods are synchronous - `.execute()` blocks
the calling thread - so the call runs via asyncio.to_thread rather than
directly inside the connector's async method, and backoff/pacing sleeps
use asyncio.sleep so they don't block the event loop while waiting. This
is what ConnectorConfig.max_retries/retry_backoff_base/retry_max_backoff/
rate_limit_per_minute actually drive - previously they were accepted as
config but never read by anything.
"""
import asyncio
import logging
import os
import random
import time
from typing import Callable, TypeVar

from googleapiclient.errors import HttpError

logger = logging.getLogger("wi_connectors.core.retry")

T = TypeVar("T")

# 403 is Google's status for both quota/rate errors AND plain permission
# errors (e.g. a revoked scope) - only these reasons mean "back off and
# retry"; any other reason at 403 is a real, non-retryable failure.
_RETRYABLE_403_REASONS = {
    "rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded", "dailyLimitExceeded",
}
# 429 is the modern "too many requests" status; 5xx are transient
# server-side failures - both are always worth retrying.
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def _is_retryable(error: HttpError) -> bool:
    status = error.resp.status if error.resp else None
    if status in _RETRYABLE_STATUS:
        return True
    if status != 403:
        return False
    reasons = {
        d.get("reason", "") for d in (error.error_details or []) if isinstance(d, dict)
    }
    return bool(reasons & _RETRYABLE_403_REASONS)


class RateLimiter:
    """Paces calls so a connector stays under its configured
    rate_limit_per_minute, independent of retry/backoff - this is what
    keeps a fast paginated fetch (thousands of messages) from bursting
    past quota in the first place, rather than only reacting after
    Google has already said no. One instance per connector, reused
    across every call it makes.
    """

    def __init__(self, calls_per_minute: int):
        self._min_interval = 60.0 / calls_per_minute if calls_per_minute > 0 else 0.0
        self._last_call_at: float | None = None

    async def wait(self) -> None:
        if self._min_interval <= 0:
            return
        now = time.monotonic()
        if self._last_call_at is not None:
            remaining = self._min_interval - (now - self._last_call_at)
            if remaining > 0:
                await asyncio.sleep(remaining)
        self._last_call_at = time.monotonic()


# Google Cloud enforces a per-project quota on top of each connection's own
# per-user limit - the RateLimiter above only paces one connector instance
# (one user), so many users syncing at once (max_concurrent_syncs, plus now
# item_concurrency within each) can still collectively burst past the
# project's own ceiling even though no single user is over theirs.
#
# Gmail and Calendar are billed as entirely separate project quotas (Google
# doesn't share one pool across APIs), so this is one RateLimiter per
# service, not one shared across both - a single combined limiter would
# either let Calendar traffic burst past its own much smaller budget, or
# needlessly throttle Gmail down to Calendar's level.
#
# Defaults are derived from Google's own published numbers, not guessed:
# - Gmail: 80,000,000 quota units/project/day. messages.get costs 20 units,
#   messages.list 5, history.list 2 - assuming a conservative ~15
#   units/call average across a real fetch mix, that's roughly
#   80,000,000 / 1440 min/day / 15 =~ 3,700 calls/min if spent evenly
#   across the day; 3000 leaves headroom for a get-heavy workload without
#   assuming perfectly even spending.
# - Calendar: 1,000,000 requests/project/day, unweighted (no per-call unit
#   cost) - 1,000,000 / 1440 =~ 694 requests/min evenly spread; 600 matches
#   Google's own per-user-per-minute figure and stays under that with
#   margin.
# Each is independently overridable, and either can be set to 0 to disable
# (per-user pacing via `rate_limiter` above still applies) - useful for
# local dev against a low-quota test project where this would otherwise
# dominate.
_PROJECT_RATE_LIMITS_PER_MINUTE = {
    "gmail": int(os.environ.get("GOOGLE_GMAIL_PROJECT_RATE_LIMIT_PER_MINUTE", "3000")),
    "calendar": int(os.environ.get("GOOGLE_CALENDAR_PROJECT_RATE_LIMIT_PER_MINUTE", "600")),
}
_DEFAULT_PROJECT_RATE_LIMIT_PER_MINUTE = int(
    os.environ.get("GOOGLE_PROJECT_RATE_LIMIT_PER_MINUTE", "600")
)
_project_rate_limiters = {
    service: RateLimiter(limit) for service, limit in _PROJECT_RATE_LIMITS_PER_MINUTE.items()
}


def _project_rate_limiter_for(service: str) -> RateLimiter:
    """One shared RateLimiter per Google service (gmail/calendar/...), so
    every connector of that type across every concurrent sync in this
    process paces against the same project-wide budget for that specific
    API. An unrecognized/future service (e.g. drive, not yet wired to a
    connector) falls back to the conservative default rather than having
    no project-wide ceiling at all.
    """
    if service not in _project_rate_limiters:
        _project_rate_limiters[service] = RateLimiter(_DEFAULT_PROJECT_RATE_LIMIT_PER_MINUTE)
    return _project_rate_limiters[service]


async def call_with_retry(  # noqa: PLR0913 - keyword-only retry policy, passed by name by each connector
    fn: Callable[[], T],
    *,
    max_retries: int,
    backoff_base: float,
    max_backoff: float,
    rate_limiter: RateLimiter,
    description: str,
    service: str,
) -> T:
    """Run one blocking googleapiclient `.execute()`-style call, retrying
    on rate-limit/quota/transient errors with exponential backoff + jitter.

    `fn` takes no arguments - pass a closure, e.g.
    `lambda: service.users().messages().get(...).execute()`. Raises the
    underlying HttpError once retries are exhausted, or immediately for a
    non-retryable error - callers must let that propagate rather than
    swallowing it, since the sync's checkpoint/failure accounting depends
    on it actually surfacing (see core/sync.py).

    `service` selects which project-wide limiter this call counts against
    (e.g. a connector's own CONNECTOR_TYPE, "gmail"/"calendar") - Gmail and
    Calendar are separate, independently-quota'd Google APIs, so pacing
    both against one shared budget would be wrong in both directions.
    """
    project_rate_limiter = _project_rate_limiter_for(service)
    for attempt in range(max_retries + 1):
        await project_rate_limiter.wait()
        await rate_limiter.wait()
        try:
            return await asyncio.to_thread(fn)
        except HttpError as e:
            if not _is_retryable(e) or attempt == max_retries:
                raise
            backoff = min(backoff_base ** attempt, max_backoff)
            # Jitter avoids many users' connectors retrying in lockstep
            # after a shared, project-wide quota trip.
            backoff += random.uniform(0, backoff * 0.1)  # noqa: S311 - backoff jitter, not security
            status = e.resp.status if e.resp else "?"
            logger.warning(
                "%s: retryable error (%s), retrying in %.1fs (attempt %d/%d)",
                description, status, backoff, attempt + 1, max_retries,
            )
            await asyncio.sleep(backoff)
    raise AssertionError("unreachable: the last attempt returns or raises")
