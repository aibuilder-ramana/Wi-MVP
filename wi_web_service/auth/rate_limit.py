"""Fixed-window rate limits: check_and_increment(key, limit, window_seconds).

Counters live in Postgres (auth.store, table auth_rate_limits), so they
hold across every replica and survive a redeploy; keys are stored as
HMACs, never as the phone number or IP itself.
"""
from wi_web_service.auth import store


async def check_and_increment(key: str, limit: int, window_seconds: int) -> bool:
    """Counts one attempt for `key`; True while it is within `limit`."""
    return await store.current().hit(key, limit, window_seconds)
