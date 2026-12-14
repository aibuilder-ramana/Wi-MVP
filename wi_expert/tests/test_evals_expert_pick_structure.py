"""The hand-run evals for the expert card (wi_expert/evals_expert_pick.py) stay
well formed: never run here (no live model calls), only their shape."""
from wi_expert import evals_expert_pick as evals


def test_every_case_expects_a_listed_expert_or_none():
    assert evals.CASES and all(set(c.ok) <= {0, evals.MEERA, evals.TAX} for c in evals.CASES)
    assert len({c.name for c in evals.CASES}) == len(evals.CASES)
    assert any(c.ok == (0,) for c in evals.CASES) and any(evals.MEERA in c.ok for c in evals.CASES)
