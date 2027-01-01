"""Fixed-window rate limits: check_and_increment(key, limit, window_seconds).

Counters live in Postgres (auth.store, table auth_rate_limits), so they
hold across every replica and survive a redeploy; keys are stored as
HMACs, never as the phone number or IP itself.
"""
from fastapi import Request

from wi_web_service.auth import store


async def check_and_increment(key: str, limit: int, window_seconds: int) -> bool:
    """Counts one attempt for `key`; True while it is within `limit`."""
    return await store.current().hit(key, limit, window_seconds)


def client_ip(request: Request) -> str:
    """The caller's IP for per-IP limits.

    X-Real-IP is what Railway's edge sets to the client's address (docs:
    networking/public-networking/specs-and-limits). X-Forwarded-For is never
    read: its first entry is whatever the client sent, so trusting it let
    anyone pick a fresh "IP" per request and get past every per-IP limit.
    Off Railway (local, tests) the socket's address is used."""
    real = request.headers.get("x-real-ip", "").strip()
    return real or (request.client.host if request.client else "unknown")
