"""Independent labelling. A reviewer gets a sheet with the messages only, in an
order and under keys that give nothing away (no label, category, group or
split), and fills in the label column. compare() then reports how far people
agree with each other and with the dataset, and what needs adjudicating.
"""
import csv
import hashlib
from collections.abc import Sequence
from itertools import combinations
from pathlib import Path

from .dataset import Example

LABELS = ("critical", "non_critical", "ambiguous")
_COLUMNS = ["key", "earlier_messages", "prompt", "label"]
# A spreadsheet would run a cell starting with one of these as a formula.
_FORMULA_STARTS = ("=", "+", "-", "@")


def blind_key(example_id: str) -> str:
    return hashlib.sha256(example_id.encode()).hexdigest()[:10]


def _cell(text: str) -> str:
    return "'" + text if text.startswith(_FORMULA_STARTS) else text


def write_sheet(examples: Sequence[Example], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=_COLUMNS)
        writer.writeheader()
        for example in sorted(examples, key=lambda e: blind_key(e.id)):
            writer.writerow({
                "key": blind_key(example.id), "earlier_messages": _cell(" | ".join(example.context)),
                "prompt": _cell(example.prompt), "label": "",
            })


def read_sheet(path: Path, examples: Sequence[Example]) -> dict[str, str]:
    """{example id: label} for the filled-in rows. Raises ValueError for a key
    that is not in the dataset or a label that is not one of LABELS."""
    ids = {blind_key(e.id): e.id for e in examples}
    found: dict[str, str] = {}
    with path.open(encoding="utf-8-sig", newline="") as file:     # -sig: spreadsheets add a byte order mark
        for number, row in enumerate(csv.DictReader(file), start=2):
            label = (row.get("label") or "").strip().lower()
            if not label:
                continue
            key = (row.get("key") or "").strip()
            if key not in ids or label not in LABELS:
                raise ValueError(f"{path.name}:{number}: unknown key or label (labels: {', '.join(LABELS)})")
            found[ids[key]] = label
    return found


def kappa(pairs: Sequence[tuple[str, str]]) -> float | None:
    """Cohen's kappa: agreement beyond chance. None if it is undefined (no
    pairs, or both always give the same single label)."""
    if not pairs:
        return None
    count = len(pairs)
    observed = sum(a == b for a, b in pairs) / count
    chance = sum(
        (sum(a == label for a, _ in pairs) / count) * (sum(b == label for _, b in pairs) / count) for label in LABELS
    )
    return None if chance >= 1 else (observed - chance) / (1 - chance)


def compare(examples: Sequence[Example], sheets: dict[str, dict[str, str]]) -> str:
    """A report over the dataset's labels and each reviewer's. Prompts are
    shown for dev examples only, so adjudicating never exposes the holdout."""
    everyone: dict[str, dict[str, str]] = {"dataset": {e.id: str(e.label) for e in examples}, **sheets}
    lines = ["# Label review", "", "| Pair | Both labelled | Agreement | Cohen's kappa |", "|---|---|---|---|"]
    for first, second in combinations(everyone, 2):
        shared = sorted(set(everyone[first]) & set(everyone[second]))
        pairs = [(everyone[first][i], everyone[second][i]) for i in shared]
        agreement = f"{sum(a == b for a, b in pairs) / len(pairs):.1%}" if pairs else "n/a"
        value = kappa(pairs)
        lines.append(f"| {first} and {second} | {len(pairs)} | {agreement} | {'n/a' if value is None else f'{value:.2f}'} |")
    lines += ["", "## To adjudicate", ""]
    disagreed = []
    for example in examples:
        given = {name: labels[example.id] for name, labels in everyone.items() if example.id in labels}
        if len(set(given.values())) > 1:
            text = f": {example.prompt!r}" if example.split == "dev" else ""
            said = ", ".join(f"{name} {label}" for name, label in given.items())
            disagreed.append(f"- `{example.id}` ({said}){text}")
    return "\n".join([*lines, *(disagreed or ["Nothing."])]) + "\n"
