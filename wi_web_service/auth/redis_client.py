"""One shared async Redis connection, matching wi_data_access.utils.database's
db_manager singleton pattern - otp.py and rate_limit.py both need it.
"""
from functools import lru_cache

from redis.asyncio import Redis

from ..config import get_settings


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(get_settings().redis.url, decode_responses=True)
