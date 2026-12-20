"""The matcher's test set (wi_expert/evals_expert_match.py) stays well formed:
never run here (no live model calls), only its shape."""
import re

from wi_expert import evals_expert_match as evals

PAGE_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def test_every_case_is_well_formed_and_named_once():
    assert len(evals.CASES) >= 50
    assert len({c.name for c in evals.CASES}) == len(evals.CASES)
    for case in evals.CASES:
        assert case.question.strip() and case.answer.strip() and case.ok, case.name
        assert all(ok == evals.NONE or PAGE_NAME.fullmatch(ok) for ok in case.ok), case.name
        assert case.min_fit is None or 0 < case.min_fit <= 1, case.name


def test_the_set_covers_cards_no_cards_and_demo_versus_real():
    groups = {c.group for c in evals.CASES}
    assert {"tech", "business", "money", "personal", "none", "tasks", "demo_vs_real", "adjacent"} <= groups
    assert sum(c.ok == (evals.NONE,) for c in evals.CASES) >= 10          # where any card would be wrong
    assert sum(evals.NONE not in c.ok for c in evals.CASES) >= 30          # where a card is expected
    assert any("\n" in c.question for c in evals.CASES)                    # a question after Wi's clarifying ones
