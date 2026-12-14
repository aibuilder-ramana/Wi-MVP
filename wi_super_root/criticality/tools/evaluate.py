"""Score a bundle on the labelled examples and write a report. Needs
JEV_API_KEY; answers are cached, so a repeat run is free.

    python -m wi_super_root.criticality.tools.evaluate --bundle criticality/v1.1 \\
        --compare criticality/v1.0 --report wi_super_root/criticality/bundles/criticality/v1.1/report-dev.md

--targets takes a file of pass marks agreed beforehand (see targets.py); they
are judged on the upper bound of the false suppression rate.

Exit code: 0 passed; 1 a target was missed; 2 some examples got no answer, or
the dataset or targets file is unusable.
"""
import argparse
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

from ..bundle import BUNDLES_DIR, Bundle, load_bundle
from ..config import get_settings
from ..dataset import EXAMPLES_DIR, load_examples, problems
from ..evaluation import CACHE_DIR, CallPolicy, Scored, metrics, report, score_examples
from ..providers import Provider
from ..targets import Targets, load_targets, unmet_targets
from ._common import live_provider


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate a bundle on the labelled examples.")
    parser.add_argument("--bundle", default=None, help="default: CRITICALITY_BUNDLE")
    parser.add_argument("--compare", default=None, help="another bundle to compare against")
    parser.add_argument("--split", default="dev", choices=["dev", "holdout"])
    parser.add_argument("--max-false-suppression", type=float, default=None, help="fail above this share, e.g. 0.05")
    parser.add_argument("--targets", type=Path, default=None, help="a JSON file of agreed pass marks")
    parser.add_argument("--report", type=Path, default=None, help="write the report here (default: print it)")
    parser.add_argument("--data-dir", type=Path, default=EXAMPLES_DIR)
    parser.add_argument("--bundles-dir", type=Path, default=BUNDLES_DIR)
    parser.add_argument("--cache-dir", type=Path, default=CACHE_DIR)
    return parser.parse_args(argv)


def _failed_marks(args: argparse.Namespace, bundle: Bundle, scored: list[Scored], targets: Targets | None) -> list[str]:
    rate = metrics(bundle, scored).false_suppression_rate
    found = []
    if args.max_false_suppression is not None and (rate is None or rate > args.max_false_suppression):
        found.append(f"false suppression rate {rate} is over the target {args.max_false_suppression}")
    if targets is not None:
        found += unmet_targets(bundle, scored, targets)
    return found


async def run(args: argparse.Namespace, provider: Provider) -> int:
    examples = load_examples(args.data_dir)
    if found := problems(examples):
        print("fix the dataset first:\n" + "\n".join(found), file=sys.stderr)
        return 2
    try:
        targets = load_targets(args.targets) if args.targets else None
    except (OSError, ValueError) as error:
        print(f"unusable targets file: {error}", file=sys.stderr)
        return 2
    chosen = [e for e in examples if e.split == args.split]
    if not chosen:
        print(f"no {args.split} examples", file=sys.stderr)
        return 2
    bundle = load_bundle(args.bundle or get_settings().bundle, args.bundles_dir)
    calls = CallPolicy(cache_dir=args.cache_dir)
    scored = await score_examples(bundle, provider, chosen, calls)
    comparison = None
    if args.compare:
        other = load_bundle(args.compare, args.bundles_dir)
        comparison = (other, await score_examples(other, provider, chosen, calls))
    text = report(bundle, scored, args.split, f"{datetime.now(UTC):%Y-%m-%d %H:%M} UTC", comparison)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
        print(f"report written to {args.report}")
    else:
        print(text)
    if failed := metrics(bundle, scored).failed:
        print(f"{failed} examples got no answer", file=sys.stderr)
        return 2
    marks = _failed_marks(args, bundle, scored, targets)
    for line in marks:
        print(line, file=sys.stderr)
    return 1 if marks else 0


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    provider = live_provider()

    async def evaluate() -> int:
        try:
            return await run(args, provider)
        finally:
            await provider.aclose()

    return asyncio.run(evaluate())


if __name__ == "__main__":
    raise SystemExit(main())
