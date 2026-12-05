"""Readiness, which /health (liveness) does not tell: is this process set up,
and has it actually classified something?

At startup the service asks Jev about a made-up request, retrying until it
works. /ready is 503 until then, so with Railway's healthcheck path set to
/ready, a missing or refused key, blocked egress or an incompatible model fails
the deploy. Once passed it stays passed: later outages are what metrics and
alerts are for, and callers fall back.
"""
import asyncio
import logging
import os

from .contract import Status
from .engine import Engine

logger = logging.getLogger("wi_criticality.readiness")

# Failed attempts before an error (reported to Sentry), logged once.
_FAILURES_BEFORE_ERROR = 5


class SelfCheck:
    def __init__(self, engine: Engine, api_key_set: bool, first_delay: float = 2.0, max_delay: float = 60.0) -> None:
        self._engine = engine
        self._api_key_set = api_key_set
        self._first_delay = first_delay
        self._max_delay = max_delay
        self.result: Status | None = None      # None: not tried yet

    async def run(self) -> None:
        """Until the check passes. Cancelled at shutdown."""
        delay, failures = self._first_delay, 0
        while True:
            try:
                self.result = await self._engine.self_check()
            except Exception:
                logger.warning("self-check crashed", exc_info=True)
                self.result = "provider_error"
            if self.result == "ok":
                logger.info("self-check passed")
                return
            failures += 1
            level = logging.ERROR if failures == _FAILURES_BEFORE_ERROR else logging.WARNING
            logger.log(level, "self-check failed", extra={"status": self.result, "attempts": failures})
            await asyncio.sleep(delay)
            delay = min(delay * 2, self._max_delay)

    def report(self) -> tuple[bool, dict[str, object]]:
        checks = {
            "api_key": self._api_key_set,
            # Read on each request, as the auth check itself does.
            "service_token": bool(os.environ.get("INTERNAL_SERVICE_TOKEN")),
            "classification": self.result or "pending",
        }
        ready = checks["api_key"] is True and checks["service_token"] is True and self.result == "ok"
        return ready, {"ready": ready, "config_version": self._engine.bundle.version, "checks": checks}
