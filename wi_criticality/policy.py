"""Turns Jev's answers into a score and a band. What a band means for the
user is the caller's decision, not this service's."""
import math

from .bundle import LogisticScoring, SingleScoring, Thresholds
from .contract import Band


def combine(scoring: SingleScoring | LogisticScoring, signals: dict[str, float]) -> float:
    """The score from the questions' probabilities. Raises KeyError if a
    question the scoring needs was not answered."""
    if isinstance(scoring, SingleScoring):
        return signals[scoring.question]
    z = scoring.intercept + sum(weight * signals[name] for name, weight in scoring.weights.items())
    return 1.0 / (1.0 + math.exp(-max(-60.0, min(60.0, z))))


def band_for(score: float | None, thresholds: Thresholds) -> Band:
    if score is None:
        return "unknown"
    if score < thresholds.suppress_below:
        return "non_critical"
    if score < thresholds.critical:
        return "uncertain"
    return "critical"
