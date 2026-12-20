"""The matcher's test set (wi_expert/evals_expert_match.py) stays well formed:
never run here (no live model calls), only its shape."""
import re

from wi_expert import evals_expert_match as evals

PAGE_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def test_every_case_is_well_formed_and_named_once():
    assert evals.TEST_SET_VERSION >= 2
    assert len(evals.CASES) >= 85
    assert len({c.name for c in evals.CASES}) == len(evals.CASES)
    for case in evals.CASES:
        assert case.question.strip() and case.answer.strip() and case.acceptable, case.name
        assert all(s == evals.NONE or PAGE_NAME.fullmatch(s) for s in case.acceptable), case.name
        assert len(set(case.acceptable)) == len(case.acceptable), case.name
        assert case.min_fit is None or 0 < case.min_fit <= 1, case.name
        assert all(note.strip() for note in case.must_cover), case.name


def test_the_set_covers_cards_no_cards_and_demo_versus_real():
    groups = {c.group for c in evals.CASES}
    assert {"tech", "business", "money", "personal", "none", "tasks", "demo_vs_real", "adjacent",
            "industry", "jurisdiction", "personal_business", "broad_word", "clarified", "context"} <= groups
    assert sum(c.acceptable == (evals.NONE,) for c in evals.CASES) >= 10  # where any card would be wrong
    assert sum(evals.NONE not in c.acceptable for c in evals.CASES) >= 30  # where a card is expected
    assert any("\n" in c.question for c in evals.CASES)                    # a question after Wi's clarifying ones


def test_context_cases_ask_the_same_question_for_different_users():
    # Plan 2.3: context must be measured on pairs, the same words for different people.
    # Each shared question has a user who requires a specific expert, so ignoring context fails.
    with_context = [c for c in evals.CASES if c.context is not None]
    questions = [c.question for c in with_context]
    shared = {q for q in questions if questions.count(q) >= 2}
    assert len(shared) >= 2
    for question in shared:
        pair = [c for c in with_context if c.question == question]
        assert any(evals.NONE not in c.acceptable for c in pair), question
        assert len({c.acceptable for c in pair}) >= 2, question                 # the users differ in outcome
