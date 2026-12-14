"""What a count of examples can show, the release pass marks, and blind
second-person labelling."""
import csv
import json
from fnmatch import fnmatch
from pathlib import Path

import pytest

from wi_super_root.criticality.bundle import load_bundle
from wi_super_root.criticality.dataset import Example
from wi_super_root.criticality.evaluation import Scored
from wi_super_root.criticality.review import blind_key, compare, kappa, read_sheet, write_sheet
from wi_super_root.criticality.stats import bounds, examples_needed
from wi_super_root.criticality.targets import Targets, load_targets, unmet_targets
from wi_super_root.criticality.tools import review

BUNDLE = load_bundle("criticality/v1.1")
PACKAGE = Path(__file__).resolve().parents[1]


# --- bounds ---------------------------------------------------------------------------

def test_no_misses_in_a_few_dozen_examples_shows_little():
    low, high = bounds(0, 31)
    assert low == 0 and high == pytest.approx(1 - 0.05 ** (1 / 31), abs=1e-9)
    assert 0.09 < high < 0.10


def test_all_successes_mirrors_none():
    assert bounds(31, 31)[0] == pytest.approx(1 - bounds(0, 31)[1], abs=1e-9) and bounds(31, 31)[1] == 1


def test_known_values_and_large_counts():
    low, high = bounds(5, 100)       # Clopper-Pearson 90% for 5 of 100
    assert (low, high) == (pytest.approx(0.0199, abs=5e-4), pytest.approx(0.1023, abs=5e-4))
    low, high = bounds(1000, 5000)
    assert 0.19 < low < 0.2 < high < 0.21


@pytest.mark.parametrize(("successes", "trials"), [(0, 0), (-1, 3), (4, 3)])
def test_impossible_counts_are_refused(successes, trials):
    with pytest.raises(ValueError):
        bounds(successes, trials)


def test_how_many_examples_a_target_needs():
    needed = examples_needed(0.02)
    assert needed == 149
    assert bounds(0, needed)[1] <= 0.02 < bounds(0, needed - 1)[1]
    with pytest.raises(ValueError):
        examples_needed(0)


# --- targets --------------------------------------------------------------------------

def _scored(count, score, category="health", label="critical", start=0):
    return [
        Scored(Example(id=f"{category}-{n:04d}", group=f"{category}-{n:04d}", prompt=f"{category} {n}", label=label,
                       category=category, split="holdout", source="synthetic"), {"critical": score}, score)
        for n in range(start, start + count)
    ]


def test_too_few_examples_fail_a_target_however_good_they_look():
    found, = unmet_targets(BUNDLE, _scored(31, 0.99), Targets(max_false_suppression_upper=0.02))
    assert "0 of 31" in found and "needs 149" in found
    assert unmet_targets(BUNDLE, _scored(149, 0.99), Targets(max_false_suppression_upper=0.02)) == []


def test_categories_are_judged_on_their_own():
    scored = _scored(100, 0.99) + _scored(20, 0.1, "safety") + _scored(80, 0.99, "safety", start=20)
    targets = Targets(max_false_suppression_upper=0.5, categories={"health": 0.05, "safety": 0.05, "legal": 0.05})
    found = unmet_targets(BUNDLE, scored, targets)
    assert [line.split(":")[0] for line in found] == ["legal", "safety"]
    assert "no critical examples" in found[0] and "20 of 100" in found[1]


def test_a_targets_file_must_set_something(tmp_path):
    path = tmp_path / "targets.json"
    path.write_text(json.dumps({"categories": {"health": 0.05}}))
    assert load_targets(path).categories == {"health": 0.05}
    for bad in ({}, {"categories": {}}, {"max_false_suppression_upper": 0}, {"typo": 1}):
        path.write_text(json.dumps(bad))
        with pytest.raises(ValueError):
            load_targets(path)


# --- blind labelling ------------------------------------------------------------------

def _example(number, label, split="dev", prompt=None, context=()):
    return Example(id=f"secretgroup-{number:03d}", group="secretgroup", prompt=prompt or f"message {number}",
                   context=list(context), label=label, category="secretcategory", split=split, source="synthetic")


EXAMPLES = [
    _example(1, "critical", context=["an earlier one"]), _example(2, "non_critical", prompt="=1+1"),
    _example(3, "ambiguous"), _example(4, "critical", split="holdout"),
]


def _fill(path, labels):
    with path.open(newline="") as file:
        rows = list(csv.DictReader(file))
    for row in rows:
        row["label"] = labels.get(row["key"], "")
    with path.open("w", newline="", encoding="utf-8-sig") as file:      # as a spreadsheet saves it
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def test_a_sheet_gives_nothing_away_and_runs_no_formulas(tmp_path):
    path = tmp_path / "sheet.csv"
    write_sheet(EXAMPLES, path)
    text = path.read_text()
    for hidden in ("secretgroup", "secretcategory", "critical", "ambiguous", "holdout", "synthetic"):
        assert hidden not in text
    assert "an earlier one" in text and ",'=1+1," in text
    keys = [row.split(",")[0] for row in text.splitlines()[1:]]
    assert keys == sorted(keys) and len(keys) == 4


def test_agreement_and_disagreements(tmp_path):
    path = tmp_path / "asha.csv"
    write_sheet(EXAMPLES, path)
    keys = [blind_key(e.id) for e in EXAMPLES]
    _fill(path, {keys[0]: "Critical ", keys[1]: "critical", keys[3]: "non_critical"})
    labels = read_sheet(path, EXAMPLES)
    assert len(labels) == 3 and labels["secretgroup-001"] == "critical"
    text = compare(EXAMPLES, {"asha": labels})
    assert "| dataset and asha | 3 | 33.3% |" in text
    assert "secretgroup-002` (dataset non_critical, asha critical): '=1+1'" in text
    assert "secretgroup-004` (dataset critical, asha non_critical)" in text and "message 4" not in text
    assert "Nothing." in compare(EXAMPLES, {"same": {e.id: e.label for e in EXAMPLES}})
    assert "n/a" in compare(EXAMPLES, {"empty": {}})


def test_kappa():
    assert kappa([("critical", "critical"), ("non_critical", "non_critical")]) == 1
    assert kappa([("critical", "critical"), ("critical", "non_critical"),
                  ("non_critical", "critical"), ("non_critical", "non_critical")]) == 0
    assert kappa([("critical", "critical")]) is None and kappa([]) is None


@pytest.mark.parametrize("row", ["{key},,x,maybe", "unknown,,x,critical"])
def test_a_bad_sheet_is_refused(tmp_path, row):
    path = tmp_path / "bad.csv"
    path.write_text("key,earlier_messages,prompt,label\n" + row.format(key=blind_key("secretgroup-001")) + "\n")
    with pytest.raises(ValueError, match=r"bad\.csv:2"):
        read_sheet(path, EXAMPLES)


def test_the_review_tool(tmp_path, capsys):
    data = tmp_path / "data"
    data.mkdir()
    (data / "all.jsonl").write_text("".join(e.model_dump_json() + "\n" for e in EXAMPLES))
    base = ["--data-dir", str(data)]
    sheet = tmp_path / "asha.csv"
    assert review.main([*base, "export", "--split", "holdout", "--out", str(sheet)]) == 0
    assert len(sheet.read_text().splitlines()) == 2
    assert review.main([*base, "export", "--out", str(sheet)]) == 1          # never overwritten
    _fill(sheet, {blind_key("secretgroup-004"): "critical"})
    assert review.main([*base, "compare", str(sheet)]) == 0
    assert "100.0%" in capsys.readouterr().out
    assert review.main([*base, "compare", str(sheet), str(sheet)]) == 1
    assert review.main([*base, "compare", str(tmp_path / "missing.csv")]) == 1


# --- packaging ------------------------------------------------------------------------

def test_every_bundle_and_example_file_ships_with_wi_super_root():
    """The package lives in wi_super_root, whose image copies the whole folder
    and installs it in place (-e), so the bundles and examples are there as
    files. Nothing may exclude them on the way."""
    root = PACKAGE.parents[1]
    dockerfile = (root / "wi_super_root" / "Dockerfile").read_text()
    assert "COPY wi_super_root /app" in dockerfile and "-e ." in dockerfile
    files = [*PACKAGE.glob("bundles/**/*.json"), *PACKAGE.glob("data/examples/*")]
    assert files
    ignored = [line.strip() for line in (root / ".railwayignore").read_text().splitlines()
               if line.strip() and not line.startswith("#")]
    for path in files:
        name = path.relative_to(root).as_posix()
        assert not any(fnmatch(name, pattern.rstrip("/") + ("*" if pattern.endswith("/") else "")) for pattern in ignored), name
