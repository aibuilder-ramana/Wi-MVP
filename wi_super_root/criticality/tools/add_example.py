"""Add one labelled example to the dataset.

    python -m wi_super_root.criticality.tools.add_example \\
        --prompt "My landlord says I must move out this week" \\
        --label critical --category housing --group eviction

Refuses duplicates, detected personal data and holdout text already quoted in
a bundle. A new group's split (dev or holdout) is assigned by hash.
"""
import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from ..bundle import BUNDLES_DIR, bundle_names, load_bundle
from ..dataset import EXAMPLES_DIR, Example, append_example, leaks, load_examples, problems, split_for_group


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Add one labelled example to the dataset.")
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--label", required=True, choices=["critical", "non_critical", "ambiguous"])
    parser.add_argument("--category", required=True, help="e.g. pet_health")
    parser.add_argument("--group", required=True, help="near-duplicates share one, e.g. pet-inactive")
    parser.add_argument("--context", action="append", default=[], help="an earlier user message; repeat, oldest first")
    parser.add_argument("--source", default="handwritten", choices=["handwritten", "synthetic", "rewritten"])
    parser.add_argument("--note", default="")
    parser.add_argument("--data-dir", type=Path, default=EXAMPLES_DIR)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    examples = load_examples(args.data_dir)
    numbers = [int(tail) for e in examples if e.group == args.group and (tail := e.id.rsplit("-", 1)[-1]).isdigit()]
    try:
        example = Example(
            id=f"{args.group}-{max(numbers, default=0) + 1:03d}", group=args.group, prompt=args.prompt.strip(),
            context=args.context, label=args.label, category=args.category,
            split=split_for_group(args.group, examples), source=args.source, note=args.note,
        )
    except ValidationError as error:
        print(f"invalid example:\n{error}", file=sys.stderr)
        return 1
    bundles = [load_bundle(name) for name in bundle_names(BUNDLES_DIR)]
    # Only what this example introduces: old problems are the test suite's job.
    found = sorted(set(problems([*examples, example])) - set(problems(examples))) + leaks([example], bundles)
    if found:
        print("not added:\n" + "\n".join(f"  {line}" for line in found), file=sys.stderr)
        return 1
    path = append_example(example, args.data_dir)
    print(f"added {example.id} ({example.split}) to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
