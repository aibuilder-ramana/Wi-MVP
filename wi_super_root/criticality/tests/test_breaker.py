from wi_super_root.criticality.breaker import CircuitBreaker


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_it_opens_after_consecutive_failures_only():
    breaker = CircuitBreaker(3, 60, Clock())
    for _ in range(2):
        breaker.failure()
    breaker.success()
    for _ in range(2):
        breaker.failure()
    assert breaker.allow() and not breaker.is_open
    breaker.failure()
    assert breaker.is_open and not breaker.allow()


def test_after_the_cooldown_one_probe_is_let_through():
    clock = Clock()
    breaker = CircuitBreaker(1, 60, clock)
    breaker.failure()
    clock.now = 59.9
    assert not breaker.allow()
    clock.now = 60
    assert breaker.allow()
    assert not breaker.allow()          # only the one probe
    breaker.failure()
    clock.now = 119.9
    assert not breaker.allow()
    clock.now = 120
    assert breaker.allow()
    breaker.success()
    assert breaker.allow() and not breaker.is_open
