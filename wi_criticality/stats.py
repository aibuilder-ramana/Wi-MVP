"""How much a count of examples can show. A rate measured on a few dozen
examples is uncertain: no misses in 31 only shows the true miss rate is
probably under 9%.

Bounds are exact binomial (Clopper-Pearson). Each end holds with CONFIDENCE
on its own, so together they are a 90% interval. They describe the examples:
they say nothing about real messages the examples don't resemble.
"""
import math
from collections.abc import Callable

CONFIDENCE = 0.95


def _at_most(successes: int, trials: int, p: float) -> float:
    """P(X <= successes) for a binomial(trials, p), with 0 < p < 1."""
    log_p, log_q = math.log(p), math.log1p(-p)
    log_all = math.lgamma(trials + 1)
    total = sum(
        math.exp(log_all - math.lgamma(i + 1) - math.lgamma(trials - i + 1) + i * log_p + (trials - i) * log_q)
        for i in range(successes + 1)
    )
    return min(total, 1.0)


def _boundary(below: Callable[[float], bool]) -> float:
    """The p in (0, 1) where `below` turns from true to false."""
    low, high = 0.0, 1.0
    for _ in range(50):
        middle = (low + high) / 2
        if below(middle):
            low = middle
        else:
            high = middle
    return (low + high) / 2


def bounds(successes: int, trials: int) -> tuple[float, float]:
    """(lower, upper) bounds on the true rate. Needs at least one trial."""
    if trials < 1 or not 0 <= successes <= trials:
        raise ValueError("need 0 <= successes <= trials and at least one trial")
    alpha = 1 - CONFIDENCE
    lower = 0.0 if successes == 0 else _boundary(lambda p: _at_most(successes - 1, trials, p) > 1 - alpha)
    upper = 1.0 if successes == trials else _boundary(lambda p: _at_most(successes, trials, p) > alpha)
    return lower, upper


def examples_needed(rate: float) -> int:
    """The fewest examples, all correct, that put the upper bound on the error
    rate at or under `rate`."""
    if not 0 < rate < 1:
        raise ValueError("rate must be between 0 and 1")
    return math.ceil(math.log(1 - CONFIDENCE) / math.log(1 - rate))
