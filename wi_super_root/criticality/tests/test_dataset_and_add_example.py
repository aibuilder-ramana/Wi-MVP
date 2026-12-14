"""The checked-in examples (CI's offline gate for any dataset or bundle
change) and the add_example tool."""
import json

import pytest

from wi_super_root.criticality.bundle import bundle_names, load_bundle
from wi_super_root.criticality.dataset import Example, leaks, load_examples, problems, split_for_group
from wi_super_root.criticality.tools import add_example

EXAMPLES = load_examples()


def _example(**changes):
    values = {
        "id": "g-001", "group": "g", "prompt": "my roof is leaking badly", "label": "critical", "category": "home",
        "split": "dev", "source": "handwritten",
    }
    return Example(**{**values, **changes})


def test_the_checked_in_examples_are_usable():
    assert problems(EXAMPLES) == []


def test_no_bundle_quotes_a_holdout_example():
    assert leaks(EXAMPLES, [load_bundle(name) for name in bundle_names()]) == []


def test_both_splits_have_both_labels():
    for split in ("dev", "holdout"):
        labels = {e.label for e in EXAMPLES if e.split == split}
        assert {"critical", "non_critical"} <= labels


def test_problems_are_found():
    found = problems([
        _example(),
        _example(prompt="something else entirely"),
        _example(id="g-002", prompt="My ROOF is leaking, badly!"),
        _example(id="g-003", prompt="another one", split="holdout"),
        _example(id="h-001", group="h", prompt="mail me at a@b.com"),
    ])
    assert [line.split(": ", 1)[1].split(" ")[0] for line in found] == ["id", "same", "group", "contains"]


def test_a_leaked_holdout_prompt_is_found_but_short_and_dev_prompts_are_ignored():
    bundle = load_bundle("criticality/v1.1")
    quoted = " ".join(bundle.texts()[0].split()[:5])
    assert len(leaks([_example(prompt=quoted, split="holdout")], [bundle])) == 1
    assert leaks([_example(prompt=quoted), _example(prompt="health", split="holdout")], [bundle]) == []


def test_a_group_keeps_its_split_and_new_groups_are_assigned_by_hash():
    assert split_for_group("g", [_example(split="holdout")]) == "holdout"
    assigned = [split_for_group(f"group-{n}", []) for n in range(500)]
    assert assigned == [split_for_group(f"group-{n}", []) for n in range(500)]
    assert 0.2 < assigned.count("holdout") / 500 < 0.4


def test_a_malformed_line_is_reported_with_its_place(tmp_path):
    (tmp_path / "x.jsonl").write_text('\n{"id": "a"}\n')
    with pytest.raises(ValueError, match=r"x\.jsonl:2"):
        load_examples(tmp_path)


def _add(tmp_path, prompt="my roof is leaking badly", *extra):
    return add_example.main([
        "--prompt", prompt, "--label", "critical", "--category", "home", "--group", "roof", "--data-dir", str(tmp_path),
        *extra,
    ])


def test_add_example_appends_with_the_next_id_and_same_split(tmp_path, capsys):
    assert _add(tmp_path) == 0
    path = tmp_path / "home.jsonl"
    path.write_text(path.read_text().rstrip("\n"))      # a hand edit that lost the newline
    assert _add(tmp_path, "the ceiling is dripping", "--context", "we have a roof problem") == 0
    first, second = [json.loads(line) for line in path.read_text().splitlines()]
    assert (first["id"], second["id"]) == ("roof-001", "roof-002")
    assert first["split"] == second["split"] and second["context"] == ["we have a roof problem"]
    assert "added roof-002" in capsys.readouterr().out


@pytest.mark.parametrize(("prompt", "reason"), [
    ("My roof is leaking badly!", "same text"),
    ("call me on 408 634 2768", "long number"),
    ("x" * 3000, "invalid example"),
])
def test_add_example_refuses_duplicates_personal_data_and_invalid_text(tmp_path, capsys, prompt, reason):
    assert _add(tmp_path) == 0
    assert _add(tmp_path, prompt) == 1
    assert reason in capsys.readouterr().err
    assert len(load_examples(tmp_path)) == 1


def test_add_example_refuses_wording_a_bundle_already_quotes(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(add_example, "split_for_group", lambda group, examples: "holdout")
    quoted = " ".join(load_bundle("criticality/v1.1").texts()[0].split()[:5])
    assert _add(tmp_path, quoted) == 1
    assert "holdout prompt appears in" in capsys.readouterr().err


def test_the_with_context_examples_load_and_are_fit_to_use():
    from wi_super_root.criticality.dataset import load_examples, problems

    examples = load_examples()
    with_context = [e for e in examples if e.category == "with_context"]
    assert len(with_context) >= 10 and all(e.about_user or e.conversation or e.summary for e in with_context)
    assert {e.label for e in with_context} == {"critical", "non_critical"}
    assert problems(examples) == []
