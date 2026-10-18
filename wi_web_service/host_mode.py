"""Which domain a request came in on decides demo vs. real - one service,
one deploy, no runtime "pick one" page. Railway's edge sets
x-forwarded-host; falling back to the bare Host header covers local/
direct testing where nothing sits in front of this service.
"""
from fastapi import Request

from .config import get_settings


def is_demo_host(request: Request) -> bool:
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    host = host.split(":")[0].strip().lower()
    return host == get_settings().app.demo_hostname.strip().lower()
