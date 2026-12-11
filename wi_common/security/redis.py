"""One shared async Redis connection (S01).

The chat events and the expert server need the same Redis. The URL comes
from wi_common's own settings, so every service reads the same REDIS_URL.
"""
from functools import lru_cache

from redis.asyncio import Redis

from wi_common.config import get_settings


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(get_settings().redis.url, decode_responses=True)


__all__ = ["get_redis"]
