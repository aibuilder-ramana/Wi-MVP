"""A made-up question put to the criticality check every few minutes, so a broken
path shows up even when no demo user is writing: a wrong URL or service token,
no route on the private network, a missing or refused Jev key, Jev itself.

Runs whenever the check is configured (JEV_API_KEY here, or the old
CRITICALITY_URL), whatever FEATURE_CRITICALITY_MODE says,
so the path can be checked before any user message is sent. It carries no user
data. The metric wi.agent.criticality.canary.age (seconds since the last good
answer, or since start-up) drives the alert.
"""
import asyncio
import contextlib
import logging
import time
from collections.abc import Iterable

from opentelemetry.metrics import CallbackOptions, Observation

from wi_common.telemetry import get_meter
from wi_super_root.agent.answers.criticality import client as criticality_client
from wi_super_root.config import get_settings
from wi_super_root.criticality import local

logger = logging.getLogger("wi_super_root.agent.answers.criticality.canary")

PROMPT = "Canary check: what is two plus two?"
# Failures in a row before an error (reported to Sentry), once per outage.
# One or two are normal while both services are being deployed.
_FAILURES_BEFORE_ERROR = 3


class Canary:
    def __init__(self) -> None:
        self._last_good: float | None = None      # None: not running
        self._failures = 0

    def started(self) -> None:
        self._last_good = time.monotonic()

    def stopped(self) -> None:
        self._last_good = None

    def age_seconds(self) -> float | None:
        return None if self._last_good is None else time.monotonic() - self._last_good

    async def check(self) -> bool:
        verdict = await criticality_client.classify(PROMPT, [])
        extra = {"status": verdict.status, "request_id": verdict.request_id, "config_version": verdict.config_version}
        if verdict.status == "ok":
            self._last_good, self._failures = time.monotonic(), 0
            logger.info("criticality canary ok", extra=extra)
            return True
        self._failures += 1
        level = logging.ERROR if self._failures == _FAILURES_BEFORE_ERROR else logging.WARNING
        logger.log(level, "criticality canary failed", extra={**extra, "failures_in_a_row": self._failures})
        return False


canary = Canary()


def _observe_age(_options: CallbackOptions) -> Iterable[Observation]:
    age = canary.age_seconds()
    return [] if age is None else [Observation(age)]


get_meter("wi.agent").create_observable_gauge(
    "wi.agent.criticality.canary.age", callbacks=[_observe_age], unit="s",
    description="Seconds since the criticality canary last got a good answer",
)


async def run(stop: asyncio.Event, first_delay_seconds: float = 30.0) -> None:
    """The background loop wi-super-root starts at boot."""
    config = get_settings().criticality
    if not config.url.strip() and not local.configured():
        return
    canary.started()
    delay = first_delay_seconds
    try:
        while not stop.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=delay)
            if stop.is_set():
                return
            try:
                await canary.check()
            except Exception:
                logger.error("criticality canary crashed", exc_info=True)
            delay = config.canary_interval_seconds
    finally:
        canary.stopped()
