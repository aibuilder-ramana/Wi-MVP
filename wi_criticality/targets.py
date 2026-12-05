"""The pass marks a bundle must meet before release, written down and
committed before anyone looks at the results. A target is a ceiling on the
*upper bound* of the false suppression rate, overall or for a category, so too
few examples fail it however good they look.

    {"max_false_suppression_upper": 0.02,
     "categories": {"health": 0.05, "safety_urgent": 0.05}}
"""
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .bundle import Bundle
from .evaluation import Scored
from .policy import band_for
from .stats import bounds, examples_needed

_Rate = Annotated[float, Field(gt=0, lt=1)]


class Targets(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_false_suppression_upper: _Rate | None = None
    categories: dict[str, _Rate] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _something(self) -> "Targets":
        if self.max_false_suppression_upper is None and not self.categories:
            raise ValueError("no targets set")
        return self


def load_targets(path: Path) -> Targets:
    """Raises ValueError or OSError if the file is missing or invalid."""
    return Targets.model_validate(json.loads(path.read_text(encoding="utf-8")))


def _unmet(name: str, bundle: Bundle, rows: Sequence[Scored], target: float) -> list[str]:
    critical = [s.score for s in rows if s.example.label == "critical" and s.score is not None]
    if not critical:
        return [f"{name}: no critical examples, so nothing can be shown (needs {examples_needed(target)})"]
    missed = sum(1 for score in critical if band_for(score, bundle.thresholds) == "non_critical")
    upper = bounds(missed, len(critical))[1]
    if upper <= target:
        return []
    return [
        f"{name}: {missed} of {len(critical)} critical examples suppressed; the upper bound {upper:.1%} is over "
        f"{target:.1%} (with no misses this needs {examples_needed(target)} critical examples)"
    ]


def unmet_targets(bundle: Bundle, scored: Sequence[Scored], targets: Targets) -> list[str]:
    """One line per target not shown to be met. Empty means all passed."""
    found = []
    if targets.max_false_suppression_upper is not None:
        found += _unmet("overall", bundle, scored, targets.max_false_suppression_upper)
    for category, target in sorted(targets.categories.items()):
        rows = [s for s in scored if s.example.category == category]
        found += _unmet(category, bundle, rows, target)
    return found
