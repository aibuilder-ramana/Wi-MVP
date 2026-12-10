"""Compatibility re-export (S01): the shared Redis client now lives in
wi_common.security.redis. Kept so existing callers/tests import the same
object and cache_clear().
"""
from wi_common.security.redis import get_redis  # noqa: F401 - re-exported for old callers

__all__ = ["get_redis"]
