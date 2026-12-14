"""Blind labelling by someone who did not write the examples or the wording.

    python -m wi_super_root.criticality.tools.review export --split holdout --out sheet-asha.csv
    # the reviewer fills in the "label" column
    python -m wi_super_root.criticality.tools.review compare sheet-asha.csv sheet-ravi.csv

Keep filled sheets out of the repository until adjudication is done.
"""
import argparse
import sys
from pathlib import Path

from ..dataset import EXAMPLES_DIR, load_examples
from ..review import compare, read_sheet, write_sheet


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Blind labelling sheets and reviewer agreement.")
    parser.add_argument("--data-dir", type=Path, default=EXAMPLES_DIR)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="write a sheet to label")
    export.add_argument("--split", default="all", choices=["dev", "holdout", "all"])
    export.add_argument("--out", type=Path, required=True)
    against = commands.add_parser("compare", help="agreement between filled sheets and the dataset")
    against.add_argument("sheets", type=Path, nargs="+")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    examples = load_examples(args.data_dir)
    if args.command == "export":
        chosen = [e for e in examples if args.split in ("all", e.split)]
        if args.out.exists():
            print(f"{args.out} already exists; not overwriting a sheet", file=sys.stderr)
            return 1
        write_sheet(chosen, args.out)
        print(f"{len(chosen)} messages written to {args.out}")
        return 0
    names = [path.stem for path in args.sheets]
    if len(set(names)) != len(names) or "dataset" in names:
        print("give each sheet a different file name, other than 'dataset'", file=sys.stderr)
        return 1
    try:
        sheets = {path.stem: read_sheet(path, examples) for path in args.sheets}
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    print(compare(examples, sheets))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
