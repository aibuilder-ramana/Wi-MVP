"""Fit a bundle's thresholds (and optionally question weights) to the dev
examples, and save the result as a new bundle. Needs JEV_API_KEY.

    python -m wi_super_root.criticality.tools.tune --bundle criticality/v1.0 \\
        --max-false-suppression 0.05 --write criticality/v1.1

Without --write it only prints the fitted values.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

from ..bundle import BUNDLES_DIR, Bundle, LogisticScoring, load_bundle
from ..config import get_settings
from ..dataset import EXAMPLES_DIR, load_examples, problems
from ..evaluation import CACHE_DIR, CallPolicy, Scored, score_examples
from ..policy import combine
from ..providers import Provider
from ..tuning import fit_logistic, fit_thresholds
from ._common import live_provider


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fit thresholds and weights on the dev examples.")
    parser.add_argument("--bundle", default=None, help="the bundle to start from (default: CRITICALITY_BUNDLE)")
    parser.add_argument("--max-false-suppression", type=float, required=True, help="e.g. 0.05")
    parser.add_argument("--min-critical-precision", type=float, default=0.8)
    parser.add_argument("--fit-weights", action="store_true", help="fit a logistic combination of all questions")
    parser.add_argument("--min-per-class", type=int, default=50, help="examples of each label needed to fit weights")
    parser.add_argument("--write", default=None, help="new bundle name, e.g. criticality/v1.1")
    parser.add_argument("--data-dir", type=Path, default=EXAMPLES_DIR)
    parser.add_argument("--bundles-dir", type=Path, default=BUNDLES_DIR)
    parser.add_argument("--cache-dir", type=Path, default=CACHE_DIR)
    return parser.parse_args(argv)


def fitted(base: Bundle, scored: list[Scored], args: argparse.Namespace) -> Bundle:
    """The base bundle with fitted values. Raises ValueError if they cannot be fitted."""
    clear = [s for s in scored if s.example.label != "ambiguous"]
    scoring = base.scoring
    if args.fit_weights:
        critical = sum(1 for s in clear if s.example.label == "critical")
        if min(critical, len(clear) - critical) < args.min_per_class:
            raise ValueError(
                f"{critical} critical and {len(clear) - critical} non-critical dev examples; "
                f"fitting weights needs {args.min_per_class} of each"
            )
        intercept, weights = fit_logistic([(s.signals, s.example.label == "critical") for s in clear])
        scoring = LogisticScoring(type="logistic", intercept=intercept, weights=weights)
    rows = [(s.example.label == "critical", combine(scoring, s.signals)) for s in clear]
    thresholds = fit_thresholds(rows, args.max_false_suppression, args.min_critical_precision)
    values = base.model_dump(exclude_none=True)
    values.update(
        version=args.write or base.version, scoring=scoring.model_dump(), thresholds=thresholds.model_dump(),
        notes=f"Fitted from {base.version} on {len(rows)} dev examples "
        f"(max false suppression {args.max_false_suppression}, min critical precision {args.min_critical_precision}).",
    )
    return Bundle.model_validate(values)


async def run(args: argparse.Namespace, provider: Provider) -> int:
    examples = load_examples(args.data_dir)
    if found := problems(examples):
        print("fix the dataset first:\n" + "\n".join(found), file=sys.stderr)
        return 2
    target = args.bundles_dir / args.write / "bundle.json" if args.write else None
    if target and target.exists():
        print(f"{args.write} already exists; released bundles are never edited", file=sys.stderr)
        return 1
    base = load_bundle(args.bundle or get_settings().bundle, args.bundles_dir)
    dev = [e for e in examples if e.split == "dev"]
    scored = await score_examples(base, provider, dev, CallPolicy(cache_dir=args.cache_dir))
    if failed := [s for s in scored if s.score is None]:
        print(f"{len(failed)} examples got no answer, e.g. {failed[0].error}", file=sys.stderr)
        return 2
    try:
        new = fitted(base, scored, args)
    except ValueError as error:   # includes pydantic's ValidationError, e.g. a bad --write name
        print(f"cannot fit: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"scoring": new.scoring.model_dump(), "thresholds": new.thresholds.model_dump()}, indent=2))
    if target:
        target.parent.mkdir(parents=True)
        target.write_text(json.dumps(new.model_dump(exclude_none=True), indent=2) + "\n", encoding="utf-8")
        load_bundle(args.write, args.bundles_dir)   # the saved file must load
        print(f"saved {args.write}; evaluate it on the holdout before releasing it")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    provider = live_provider()

    async def tune() -> int:
        try:
            return await run(args, provider)
        finally:
            await provider.aclose()

    return asyncio.run(tune())


if __name__ == "__main__":
    raise SystemExit(main())
