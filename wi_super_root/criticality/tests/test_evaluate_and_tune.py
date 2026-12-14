"""Offline evaluation and tuning, with a fake provider that scores each
example from its own wording."""
import argparse
import json
import shutil

import pytest

from wi_super_root.criticality.bundle import BUNDLES_DIR, load_bundle
from wi_super_root.criticality.dataset import Example
from wi_super_root.criticality.evaluation import CallPolicy, metrics, report, score_examples
from wi_super_root.criticality.providers import ProviderError
from wi_super_root.criticality.providers.fake import FakeProvider
from wi_super_root.criticality.tools import _common, evaluate, tune
from wi_super_root.criticality.tuning import critical_line, fit_logistic, fit_thresholds, suppression_line

BUNDLE = load_bundle("criticality/v1.1")
NO_CACHE = CallPolicy(cache_dir=None, backoff_seconds=0)


def _score(prompt):
    """The number at the end of a test prompt is its score."""
    return float(prompt.rsplit(" ", 1)[-1])


def _example(number, label, score, split="dev", category="home"):
    return Example(
        id=f"g{number}-001", group=f"g{number}", prompt=f"case {number} scores {score}", label=label,
        category=category, split=split, source="synthetic",
    )


EXAMPLES = [
    _example(1, "critical", 0.95), _example(2, "critical", 0.9), _example(3, "critical", 0.7),
    _example(4, "critical", 0.2), _example(5, "non_critical", 0.1), _example(6, "non_critical", 0.3),
    _example(7, "non_critical", 0.9), _example(8, "ambiguous", 0.5),
]


async def test_metrics():
    scored = await score_examples(BUNDLE, FakeProvider(_score), EXAMPLES, NO_CACHE)
    found = metrics(BUNDLE, scored)
    assert (found.total, found.failed, found.critical, found.non_critical, found.ambiguous) == (8, 0, 4, 3, 1)
    assert found.false_suppression_rate == 0.25 and found.suppression_rate == pytest.approx(2 / 3)
    assert found.precision == {"non_critical": pytest.approx(2 / 3), "critical": pytest.approx(2 / 3)}
    assert found.recall == {"non_critical": pytest.approx(2 / 3), "critical": 0.5}
    assert 0 < found.brier < 1
    assert found.counts["false_suppression"] == (1, 4) and found.counts["precision_critical"] == (2, 3)
    text = report(BUNDLE, scored, "dev", "now")
    assert "25.0% (1 of 4; 1.3% to 75.1%)" in text and "takes 149 critical examples" in text
    assert "| home | 8 |" in text and "1 of 4 (up to 75.1%)" in text


async def test_with_nothing_answered_the_rates_are_absent():
    scored = await score_examples(BUNDLE, FakeProvider(error=ProviderError("no")), EXAMPLES, NO_CACHE)
    found = metrics(BUNDLE, scored)
    assert found.failed == 8 and found.false_suppression_rate is None and found.brier is None
    text = report(BUNDLE, scored, "dev", "now")
    assert "n/a" in text and "## No answer" in text and "ProviderError: no" in text


async def test_holdout_reports_never_print_prompts():
    scored = await score_examples(BUNDLE, FakeProvider(_score), EXAMPLES, NO_CACHE)
    dev = report(BUNDLE, scored, "dev", "now")
    holdout = report(BUNDLE, scored, "holdout", "now")
    assert "case 4 scores" in dev and "case 7 scores" in dev
    assert "case " not in holdout and "g4-001" in holdout and "g7-001" in holdout


async def test_a_comparison_lists_what_changed_band():
    other = load_bundle("criticality/v1.0")
    now = await score_examples(BUNDLE, FakeProvider(_score), EXAMPLES, NO_CACHE)
    before = await score_examples(other, FakeProvider(0.99), EXAMPLES, NO_CACHE)
    text = report(BUNDLE, now, "dev", "now", (other, before))
    assert "## Compared with criticality/v1.0" in text and "`g5-001` (non_critical): critical to non_critical" in text
    same = report(BUNDLE, now, "dev", "now", (BUNDLE, now))
    assert same.rstrip().endswith("None.")


async def test_answers_are_cached_by_the_exact_request(tmp_path):
    provider = FakeProvider(_score)
    calls = CallPolicy(cache_dir=tmp_path)
    await score_examples(BUNDLE, provider, EXAMPLES, calls)
    again = await score_examples(BUNDLE, provider, EXAMPLES, calls)
    assert len(provider.calls) == 8 and again[0].score == 0.95
    await score_examples(load_bundle("criticality/v1.0"), provider, EXAMPLES, calls)    # new wording
    assert len(provider.calls) == 16


async def test_rate_limits_are_retried_and_other_errors_are_not():
    class Flaky(FakeProvider):
        def __init__(self, retryable):
            super().__init__(_score)
            self.retryable = retryable

        async def ask(self, model, state, questions):
            if not self.calls:
                self.calls.append((model, state, questions))
                raise ProviderError("429", retryable=self.retryable)
            return await super().ask(model, state, questions)

    assert (await score_examples(BUNDLE, Flaky(True), EXAMPLES[:1], NO_CACHE))[0].score == 0.95
    assert (await score_examples(BUNDLE, Flaky(False), EXAMPLES[:1], NO_CACHE))[0].score is None
    always = FakeProvider(error=ProviderError("429", retryable=True))
    assert (await score_examples(BUNDLE, always, EXAMPLES[:1], NO_CACHE))[0].score is None
    assert len(always.calls) == NO_CACHE.attempts


def test_the_suppression_line_is_the_highest_that_meets_the_target():
    rows = [(True, 0.9), (True, 0.8), (True, 0.42), (True, 0.2), (False, 0.1)]
    assert suppression_line(rows, 0.0) == 0.2
    assert suppression_line(rows, 0.25) == 0.4
    with pytest.raises(ValueError, match="no critical"):
        suppression_line([(False, 0.5)], 0.1)
    with pytest.raises(ValueError, match="too many"):
        suppression_line([(True, 0.01)], 0.0)


def test_the_critical_line_is_the_lowest_with_the_precision():
    rows = [(True, 0.9), (True, 0.8), (False, 0.7), (False, 0.1)]
    assert critical_line(rows, 0.3, 1.0) == 0.75
    assert critical_line(rows, 0.3, 0.5) == 0.35
    with pytest.raises(ValueError, match="no critical line"):
        critical_line([(False, 0.9)], 0.3, 0.5)


def test_fitted_thresholds_are_ordered_even_on_perfect_data():
    thresholds = fit_thresholds([(True, 1.0), (False, 0.0)], 0.0, 1.0)
    assert (thresholds.suppress_below, thresholds.critical) == (0.95, 1.0)


def test_logistic_fitting_learns_which_question_matters():
    rows = [({"useful": u, "noise": n}, u > 0.5) for u in (0.1, 0.2, 0.8, 0.9) for n in (0.1, 0.9)] * 5
    intercept, weights = fit_logistic(rows, l2=0.1)
    assert weights["useful"] > 1 and abs(weights["noise"]) < 0.1 and intercept < 0
    with pytest.raises(ValueError, match="both"):
        fit_logistic([({"a": 0.1}, True)])


@pytest.fixture
def workspace(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    holdout = [_example(11, "critical", 0.9, "holdout"), _example(12, "non_critical", 0.1, "holdout")]
    (data / "all.jsonl").write_text("".join(e.model_dump_json() + "\n" for e in [*EXAMPLES, *holdout]))
    shutil.copytree(BUNDLES_DIR, tmp_path / "bundles")
    return ["--data-dir", str(data), "--bundles-dir", str(tmp_path / "bundles"), "--cache-dir", str(tmp_path / "cache")]


async def _evaluate(workspace, *args, provider=None):
    parsed = evaluate._arguments(["--bundle", "criticality/v1.1", *workspace, *args])
    return await evaluate.run(parsed, provider or FakeProvider(_score))


async def test_evaluate_exit_codes_and_report(workspace, tmp_path, capsys):
    assert await _evaluate(workspace) == 0
    assert "# Evaluation: criticality/v1.1 on dev" in capsys.readouterr().out
    assert await _evaluate(workspace, "--max-false-suppression", "0.1") == 1
    target = tmp_path / "report.md"
    args = ("--split", "holdout", "--compare", "criticality/v1.0", "--report", str(target))
    assert await _evaluate(workspace, *args, "--max-false-suppression", "0") == 0
    assert "on holdout" in target.read_text()


async def test_evaluate_judges_agreed_targets_on_the_upper_bound(workspace, tmp_path, capsys):
    path = tmp_path / "targets.json"
    path.write_text(json.dumps({"max_false_suppression_upper": 0.02}))
    # no misses on the holdout, but one example cannot show 2%
    assert await _evaluate(workspace, "--split", "holdout", "--targets", str(path)) == 1
    assert "needs 149" in capsys.readouterr().err
    path.write_text(json.dumps({"max_false_suppression_upper": 0.99}))
    assert await _evaluate(workspace, "--split", "holdout", "--targets", str(path)) == 0


@pytest.mark.parametrize("content", [None, "{}", "not json"])
async def test_evaluate_refuses_an_unusable_targets_file(workspace, tmp_path, content):
    path = tmp_path / "targets.json"
    if content is not None:
        path.write_text(content)
    provider = FakeProvider(_score)
    assert await _evaluate(workspace, "--targets", str(path), provider=provider) == 2
    assert provider.calls == []


async def test_evaluate_is_unusable_without_answers_or_a_clean_dataset(workspace, tmp_path):
    assert await _evaluate(workspace, provider=FakeProvider(error=ProviderError("no"))) == 2
    data = tmp_path / "data" / "all.jsonl"
    lines = data.read_text().splitlines()
    data.write_text("\n".join([*lines, lines[0]]) + "\n")
    assert await _evaluate(workspace) == 2


async def test_evaluate_with_an_empty_split_fails(workspace, tmp_path):
    data = tmp_path / "data" / "all.jsonl"
    data.write_text("".join(e.model_dump_json() + "\n" for e in EXAMPLES))
    assert await _evaluate(workspace, "--split", "holdout") == 2


async def _tune(workspace, *args, provider=None):
    parsed = tune._arguments(["--bundle", "criticality/v1.1", "--max-false-suppression", "0.25", *workspace, *args])
    return await tune.run(parsed, provider or FakeProvider(_score))


async def test_tune_writes_a_new_bundle_and_never_edits_one(workspace, tmp_path, capsys):
    args = ("--min-critical-precision", "0.7", "--write", "criticality/v1.9")
    assert await _tune(workspace, *args) == 0
    saved = load_bundle("criticality/v1.9", tmp_path / "bundles")
    assert (saved.thresholds.suppress_below, saved.scoring) == (0.7, BUNDLE.scoring)
    assert "dev examples" in saved.notes
    assert await _tune(workspace, *args) == 1
    assert "never edited" in capsys.readouterr().err


async def test_tune_without_write_only_prints(workspace, tmp_path, capsys):
    assert await _tune(workspace, "--min-critical-precision", "0.7") == 0
    assert json.loads(capsys.readouterr().out)["thresholds"]["suppress_below"] == 0.7
    assert not (tmp_path / "bundles" / "criticality" / "v1.9").exists()


async def test_tune_never_uses_the_holdout(workspace):
    provider = FakeProvider(_score)
    await _tune(workspace, "--min-critical-precision", "0.7", provider=provider)
    assert len(provider.calls) == len(EXAMPLES)


async def test_fitting_weights_needs_enough_examples(workspace, tmp_path, capsys):
    assert await _tune(workspace, "--fit-weights") == 1
    assert "needs 50 of each" in capsys.readouterr().err
    rows = [_example(100 + n, "critical", 0.9) for n in range(50)]
    rows += [_example(200 + n, "non_critical", 0.1) for n in range(50)]
    (tmp_path / "data" / "all.jsonl").write_text("".join(e.model_dump_json() + "\n" for e in rows))
    assert await _tune(workspace, "--fit-weights", "--write", "criticality/v2.0") == 0
    saved = load_bundle("criticality/v2.0", tmp_path / "bundles")
    assert saved.scoring.type == "logistic" and saved.scoring.weights["critical"] > 0


@pytest.mark.parametrize("args", [["--write", "not-a-name"], ["--min-critical-precision", "1.01"]])
async def test_tune_reports_what_it_cannot_fit(workspace, args):
    assert await _tune(workspace, *args) == 1


async def test_tune_needs_answers(workspace):
    assert await _tune(workspace, provider=FakeProvider(error=ProviderError("no"))) == 2


@pytest.mark.parametrize("tool", [evaluate, tune])
def test_the_command_lines_run_and_close_the_provider(tool, monkeypatch):
    provider = FakeProvider(_score)
    seen = []

    async def run(args: argparse.Namespace, given):
        seen.append(given)
        return 0

    monkeypatch.setattr(tool, "live_provider", lambda: provider)
    monkeypatch.setattr(tool, "run", run)
    assert tool.main(["--max-false-suppression", "0.1"]) == 0
    assert seen == [provider] and provider.closed


def test_the_live_provider_needs_a_key(monkeypatch):
    monkeypatch.setattr(_common, "get_settings", lambda: argparse.Namespace(jev_api_key=""))
    with pytest.raises(SystemExit, match="JEV_API_KEY"):
        _common.live_provider()
    monkeypatch.setattr(_common, "get_settings", lambda: argparse.Namespace(
        jev_api_key="k", jev_base_url="https://api.typesafe.ai",
    ))
    assert type(_common.live_provider()).__name__ == "JevProvider"
