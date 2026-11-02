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


def is_demo_eligible(request: Request, phone_number: str | None) -> bool:
    """True for a demo.getwi.app visitor OR a specific beta.getwi.app
    phone number allowlisted for demo treatment (see config.AppConfig.
    demo_phone_allowlist) - there is no separate "demo.getwi.app feature,"
    just this one eligibility check with two ways to satisfy it. Use this,
    not is_demo_host alone, for anything gating demo treatment of an
    account or login rather than something genuinely host-specific (e.g.
    the demo intro page, or blocking real Google OAuth on the demo host).
    """
    return is_demo_host(request) or get_settings().app.is_demo_phone(phone_number)
