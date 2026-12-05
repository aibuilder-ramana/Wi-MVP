"""Offline evaluation of a bundle on the labelled examples. Sends the same
request the live service would, and caches each answer by the exact request,
so only changed wording or new examples cost a call.

The headline number is the false suppression rate: critical examples scored
below the suppression line, which in "gate" mode would lose their carousels.
"""
import asyncio
import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .bundle import Bundle
from .contract import Band
from .dataset import Example
from .policy import band_for, combine
from .providers.base import Provider, ProviderError
from .stats import bounds, examples_needed

CACHE_DIR = Path(__file__).resolve().parent / "data" / ".cache"
BANDS: tuple[Band, ...] = ("non_critical", "uncertain", "critical")


@dataclass(frozen=True)
class CallPolicy:
    """How the offline run calls the provider. Unlike the live service it
    retries rate limits, with backoff."""

    cache_dir: Path | None = CACHE_DIR      # None: no cache
    concurrency: int = 4
    attempts: int = 4
    backoff_seconds: float = 1.0


@dataclass(frozen=True)
class Scored:
    example: Example
    signals: dict[str, float]
    score: float | None      # None: the provider gave no usable answer
    error: str = ""


@dataclass(frozen=True)
class Metrics:
    total: int
    failed: int
    critical: int
    non_critical: int
    ambiguous: int
    false_suppression_rate: float | None   # critical scored below the line
    suppression_rate: float | None         # non-critical scored below the line
    precision: dict[str, float | None]
    recall: dict[str, float | None]
    brier: float | None
    # (how many, out of how many) behind each rate above, for its bounds
    counts: dict[str, tuple[int, int]]


def _cache_key(model: str, state: dict[str, object], questions: dict[str, object]) -> str:
    request = json.dumps([model, state, questions], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(request.encode()).hexdigest()


async def _signals(bundle: Bundle, provider: Provider, example: Example, calls: CallPolicy) -> dict[str, float]:
    state, questions = bundle.build_request(
        example.prompt, example.context, conversation=[(m.role, m.text) for m in example.conversation],
        summary=example.summary, about_user=example.about_user,
    )
    cached = calls.cache_dir / f"{_cache_key(bundle.model, state, questions)}.json" if calls.cache_dir else None
    if cached and cached.exists():
        stored: dict[str, float] = json.loads(cached.read_text(encoding="utf-8"))
        return stored
    for attempt in range(1, calls.attempts + 1):
        try:
            answer = await provider.ask(bundle.model, state, questions)
            break
        except ProviderError as error:
            if not error.retryable or attempt == calls.attempts:
                raise
            await asyncio.sleep(calls.backoff_seconds * 2 ** (attempt - 1))
    if cached:
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps(answer.signals), encoding="utf-8")
    return answer.signals


async def score_examples(
    bundle: Bundle, provider: Provider, examples: Sequence[Example], calls: CallPolicy | None = None,
) -> list[Scored]:
    calls = calls or CallPolicy()
    limit = asyncio.Semaphore(calls.concurrency)

    async def one(example: Example) -> Scored:
        async with limit:
            try:
                signals = await _signals(bundle, provider, example, calls)
                return Scored(example, signals, combine(bundle.scoring, signals))
            except (ProviderError, KeyError) as error:
                return Scored(example, {}, None, f"{type(error).__name__}: {error}")

    return list(await asyncio.gather(*(one(example) for example in examples)))


def _ratio(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def metrics(bundle: Bundle, scored: Sequence[Scored]) -> Metrics:
    """Ambiguous examples are counted but left out of every rate. For a band,
    the "right" label is non_critical for non_critical and critical for the
    critical band; the uncertain band has no right label."""
    answered = [(s.example.label, s.score) for s in scored if s.score is not None]
    clear = [(label, score) for label, score in answered if label != "ambiguous"]
    line = bundle.thresholds.suppress_below
    count = {label: sum(1 for found, _ in clear if found == label) for label in ("critical", "non_critical")}
    below = {label: sum(1 for found, score in clear if found == label and score < line) for label in count}
    precision: dict[str, float | None] = {}
    recall: dict[str, float | None] = {}
    counts = {
        "false_suppression": (below["critical"], count["critical"]),
        "suppression": (below["non_critical"], count["non_critical"]),
    }
    for band in ("non_critical", "critical"):
        in_band = [label for label, score in clear if band_for(score, bundle.thresholds) == band]
        right = sum(1 for label in in_band if label == band)
        precision[band] = _ratio(right, len(in_band))
        recall[band] = _ratio(right, count[band])
        counts[f"precision_{band}"] = (right, len(in_band))
        counts[f"recall_{band}"] = (right, count[band])
    errors = [(score - (label == "critical")) ** 2 for label, score in clear]
    return Metrics(
        total=len(scored),
        failed=len(scored) - len(answered),
        critical=count["critical"],
        non_critical=count["non_critical"],
        ambiguous=len(answered) - len(clear),
        false_suppression_rate=_ratio(below["critical"], count["critical"]),
        suppression_rate=_ratio(below["non_critical"], count["non_critical"]),
        precision=precision,
        recall=recall,
        brier=sum(errors) / len(errors) if errors else None,
        counts=counts,
    )


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def _bounded(found: Metrics, name: str, value: float | None) -> str:
    """The rate with the count behind it and the bounds that count allows."""
    successes, trials = found.counts[name]
    if value is None:
        return "n/a"
    low, high = bounds(successes, trials)
    return f"{value:.1%} ({successes} of {trials}; {low:.1%} to {high:.1%})"


def _metric_rows(found: Metrics) -> list[tuple[str, str]]:
    return [
        ("False suppression rate (critical below the line)",
         _bounded(found, "false_suppression", found.false_suppression_rate)),
        ("Suppression rate (non-critical below the line)", _bounded(found, "suppression", found.suppression_rate)),
        ("Critical band precision", _bounded(found, "precision_critical", found.precision["critical"])),
        ("Critical band recall", _bounded(found, "recall_critical", found.recall["critical"])),
        ("Non-critical band precision", _bounded(found, "precision_non_critical", found.precision["non_critical"])),
        ("Non-critical band recall", _bounded(found, "recall_non_critical", found.recall["non_critical"])),
        ("Brier score (lower is better)", "n/a" if found.brier is None else f"{found.brier:.3f}"),
    ]


def _category_table(bundle: Bundle, scored: Sequence[Scored]) -> list[str]:
    lines = ["| Category | Examples | " + " | ".join(BANDS) + " | Critical suppressed |", "|---|---|---|---|---|---|"]
    for category in sorted({s.example.category for s in scored}):
        rows = [s for s in scored if s.example.category == category and s.score is not None]
        bands = [band_for(s.score, bundle.thresholds) for s in rows]
        critical = [band for s, band in zip(rows, bands, strict=True) if s.example.label == "critical"]
        lost = "none labelled critical"
        if critical:
            missed = critical.count("non_critical")
            lost = f"{missed} of {len(critical)} (up to {bounds(missed, len(critical))[1]:.1%})"
        lines.append(f"| {category} | {len(rows)} | " + " | ".join(str(bands.count(b)) for b in BANDS) + f" | {lost} |")
    return lines


def _calibration_table(scored: Sequence[Scored]) -> list[str]:
    """In each score range, how often the label really was critical."""
    lines = ["| Score range | Examples | Share labelled critical |", "|---|---|---|"]
    clear = [s for s in scored if s.score is not None and s.example.label != "ambiguous"]
    for low in (0.0, 0.2, 0.4, 0.6, 0.8):
        inside = [s for s in clear if s.score is not None and low <= s.score and (s.score < low + 0.2 or low == 0.8)]
        share = _ratio(sum(1 for s in inside if s.example.label == "critical"), len(inside))
        lines.append(f"| {low:.1f} to {low + 0.2:.1f} | {len(inside)} | {_percent(share)} |")
    return lines


def _wrong(bundle: Bundle, scored: Sequence[Scored], show_text: bool) -> list[str]:
    """Clear examples that landed in the opposite band. Holdout prompts are
    never printed, so they cannot shape the next wording."""
    opposite = {"critical": "non_critical", "non_critical": "critical"}
    lines = []
    for item in scored:
        if item.score is None or opposite.get(item.example.label) != band_for(item.score, bundle.thresholds):
            continue
        text = f": {item.example.prompt!r}" if show_text else ""
        lines.append(f"- `{item.example.id}` labelled {item.example.label}, scored {item.score:.2f}{text}")
    return lines or ["None."]


def _comparison(
    bundle: Bundle, scored: Sequence[Scored], other: Bundle, other_scored: Sequence[Scored],
) -> list[str]:
    now, before = metrics(bundle, scored), metrics(other, other_scored)
    lines = [f"| Metric | {other.version} | {bundle.version} |", "|---|---|---|"]
    lines += [f"| {name} | {old} | {new} |" for (name, old), (_, new) in zip(_metric_rows(before), _metric_rows(now), strict=True)]
    previous = {s.example.id: band_for(s.score, other.thresholds) for s in other_scored}
    changed = [
        f"- `{s.example.id}` ({s.example.label}): {previous[s.example.id]} to {band_for(s.score, bundle.thresholds)}"
        for s in scored
        if s.example.id in previous and previous[s.example.id] != band_for(s.score, bundle.thresholds)
    ]
    return [*lines, "", "Examples whose band changed:", "", *(changed or ["None."])]


def report(
    bundle: Bundle, scored: Sequence[Scored], split: str, generated: str,
    comparison: tuple[Bundle, Sequence[Scored]] | None = None,
) -> str:
    found = metrics(bundle, scored)
    thresholds = bundle.thresholds
    lines = [
        f"# Evaluation: {bundle.version} on {split}",
        "",
        f"Generated {generated}. Model `{bundle.model}`. Suppression line {thresholds.suppress_below}, "
        f"critical line {thresholds.critical}.",
        "",
        f"{found.total} examples: {found.critical} critical, {found.non_critical} non-critical, "
        f"{found.ambiguous} ambiguous (not in the rates), {found.failed} with no answer.",
        "",
        "Each range is what that count allows (exact binomial; each end holds with 95% confidence). With no "
        f"misses, showing a false suppression rate under 2% takes {examples_needed(0.02)} critical examples. The "
        "ranges describe these examples only, not real messages unlike them.",
        "",
        "| Metric | Value |", "|---|---|",
        *[f"| {name} | {value} |" for name, value in _metric_rows(found)],
        "", "## By category", "", *_category_table(bundle, scored),
        "", "## Calibration", "", *_calibration_table(scored),
        "", "## Opposite-band results", "", *_wrong(bundle, scored, show_text=split == "dev"),
    ]
    if comparison:
        lines += ["", f"## Compared with {comparison[0].version}", "", *_comparison(bundle, scored, *comparison)]
    failures = [f"- `{s.example.id}`: {s.error}" for s in scored if s.score is None]
    if failures:
        lines += ["", "## No answer", "", *failures]
    return "\n".join(lines) + "\n"
