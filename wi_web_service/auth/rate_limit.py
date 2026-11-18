"""In-process INCR+EXPIRE counters - same check_and_increment(key, limit,
window_seconds) -> bool interface redis_client.py's get_redis() would back,
so swapping this for the real Redis-backed version later (multi-instance
safe, survives a restart) is a one-file change, not a call-site rewrite.

Known limitation, accepted for now: this only limits within one running
process. A restart clears every counter, and if this service ever runs
more than one replica, each gets its own independent counters - fine for
the current single-instance deployment, not fine once that changes.
"""
import time
from typing import Dict, Tuple

_counters: dict[str, tuple[int, float]] = {}  # key -> (count, resets_at)


async def check_and_increment(key: str, limit: int, window_seconds: int) -> bool:
    now = time.monotonic()
    count, resets_at = _counters.get(key, (0, 0.0))
    if now >= resets_at:
        count, resets_at = 0, now + window_seconds
    count += 1
    _counters[key] = (count, resets_at)
    return count <= limit
