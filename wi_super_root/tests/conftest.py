"""Shared test setup for wi_super_root."""
import pytest

from wi_super_root.config import get_settings


@pytest.fixture(autouse=True)
def _no_clarification_model_calls(monkeypatch):
    """Clarification inside get_answer is on by default in production; in
    tests it is off unless a test turns it on (test_clarify_in_answer.py
    stubs its model), so no test ever reaches a real model through it."""
    monkeypatch.setattr(get_settings().agent, "clarify_in_answer", "off")
