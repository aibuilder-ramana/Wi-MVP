"""Fitting thresholds and score weights to the dev examples. Never give these
the holdout: it is what shows whether the fit is real.

Thresholds move in coarse steps on purpose - the vendor warns against fitting
them closely to a small set of cases.
"""
import math
from collections.abc import Sequence

from .bundle import Thresholds

STEP = 0.05
_GRID = [round(STEP * i, 2) for i in range(1, int(1 / STEP) + 1)]

Labelled = tuple[bool, float]      # (is critical, score)


def suppression_line(rows: Sequence[Labelled], max_false_suppression: float) -> float:
    """The highest line that suppresses at most that share of the critical
    examples."""
    critical = [score for is_critical, score in rows if is_critical]
    if not critical:
        raise ValueError("no critical examples to fit on")
    allowed = [t for t in _GRID if sum(1 for s in critical if s < t) / len(critical) <= max_false_suppression]
    if not allowed:
        raise ValueError(f"even a line of {STEP} suppresses too many critical examples")
    return max(allowed)


def critical_line(rows: Sequence[Labelled], above: float, min_precision: float) -> float:
    """The lowest line over `above` where at least that share of the examples
    at or over it are critical."""
    for line in (t for t in _GRID if t > above):
        inside = [is_critical for is_critical, score in rows if score >= line]
        if inside and sum(inside) / len(inside) >= min_precision:
            return line
    raise ValueError(f"no critical line above {above} reaches precision {min_precision}")


def fit_thresholds(rows: Sequence[Labelled], max_false_suppression: float, min_critical_precision: float) -> Thresholds:
    """The highest suppression line that meets the target and still leaves room
    for a critical line above it."""
    highest = suppression_line(rows, max_false_suppression)
    for line in (t for t in reversed(_GRID) if t <= highest):
        try:
            return Thresholds(suppress_below=line, critical=critical_line(rows, line, min_critical_precision))
        except ValueError:     # nothing precise enough above this line; try a lower one
            continue
    raise ValueError(f"no pair of lines reaches critical precision {min_critical_precision}")


def fit_logistic(
    rows: Sequence[tuple[dict[str, float], bool]], *, l2: float = 1.0, iterations: int = 5000, rate: float = 0.5,
) -> tuple[float, dict[str, float]]:
    """(intercept, weights) of a logistic combination of the question scores,
    by gradient descent with an L2 penalty that keeps small datasets from
    producing extreme weights."""
    if len({is_critical for _, is_critical in rows}) < 2:
        raise ValueError("fitting weights needs both critical and non-critical examples")
    names = sorted(rows[0][0])
    intercept = 0.0
    weights = dict.fromkeys(names, 0.0)
    count = len(rows)
    for _ in range(iterations):
        gradient_intercept = 0.0
        gradient = dict.fromkeys(names, 0.0)
        for signals, is_critical in rows:
            z = intercept + sum(weights[n] * signals[n] for n in names)
            error = 1.0 / (1.0 + math.exp(-max(-60.0, min(60.0, z)))) - is_critical
            gradient_intercept += error
            for name in names:
                gradient[name] += error * signals[name]
        intercept -= rate * gradient_intercept / count
        for name in names:
            weights[name] -= rate * (gradient[name] + l2 * weights[name]) / count
    return round(intercept, 4), {name: round(value, 4) for name, value in weights.items()}
