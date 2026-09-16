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
import random
import time
from typing import Callable, Optional, TypeVar

from googleapiclient.errors import HttpError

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
        self._last_call_at: Optional[float] = None

    async def wait(self) -> None:
        if self._min_interval <= 0:
            return
        now = time.monotonic()
        if self._last_call_at is not None:
            remaining = self._min_interval - (now - self._last_call_at)
            if remaining > 0:
                await asyncio.sleep(remaining)
        self._last_call_at = time.monotonic()


async def call_with_retry(
    fn: Callable[[], T],
    *,
    max_retries: int,
    backoff_base: float,
    max_backoff: float,
    rate_limiter: RateLimiter,
    description: str,
) -> T:
    """Run one blocking googleapiclient `.execute()`-style call, retrying
    on rate-limit/quota/transient errors with exponential backoff + jitter.

    `fn` takes no arguments - pass a closure, e.g.
    `lambda: service.users().messages().get(...).execute()`. Raises the
    underlying HttpError once retries are exhausted, or immediately for a
    non-retryable error - callers must let that propagate rather than
    swallowing it, since the sync's checkpoint/failure accounting depends
    on it actually surfacing (see sync/runner.py).
    """
    for attempt in range(max_retries + 1):
        await rate_limiter.wait()
        try:
            return await asyncio.to_thread(fn)
        except HttpError as e:
            if not _is_retryable(e) or attempt == max_retries:
                raise
            backoff = min(backoff_base ** attempt, max_backoff)
            # Jitter avoids many users' connectors retrying in lockstep
            # after a shared, project-wide quota trip.
            backoff += random.uniform(0, backoff * 0.1)
            status = e.resp.status if e.resp else "?"
            print(
                f"{description}: retryable error ({status}), retrying in "
                f"{backoff:.1f}s (attempt {attempt + 1}/{max_retries})"
            )
            await asyncio.sleep(backoff)
