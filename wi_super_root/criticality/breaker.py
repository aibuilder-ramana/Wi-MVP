"""A small per-process circuit breaker: after several failures in a row, stop
calling Jev for a while, then let one request through to test it."""
import time
from collections.abc import Callable


class CircuitBreaker:
    def __init__(self, max_failures: int, cooldown_seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._max_failures = max_failures
        self._cooldown = cooldown_seconds
        self._clock = clock
        self._failures = 0
        self._opened_at: float | None = None

    @property
    def is_open(self) -> bool:
        return self._opened_at is not None

    def allow(self) -> bool:
        """True if a call may be made now. While open, one call is allowed
        per cooldown period."""
        if self._opened_at is None:
            return True
        if self._clock() - self._opened_at < self._cooldown:
            return False
        self._opened_at = self._clock()   # others wait another period unless this probe succeeds
        return True

    def success(self) -> None:
        self._failures = 0
        self._opened_at = None

    def failure(self) -> None:
        self._failures += 1
        if self._failures >= self._max_failures:
            self._opened_at = self._clock()
