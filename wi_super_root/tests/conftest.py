"""Shared test setup for wi_super_root."""
import pytest

from wi_super_root.agent.tools.drafts import awaiting
from wi_super_root.config import get_settings


@pytest.fixture(autouse=True)
def _no_clarification_model_calls(monkeypatch):
    """Clarification inside get_answer is on by default in production; in
    tests it is off unless a test turns it on (test_clarify_in_answer.py
    stubs its model), so no test ever reaches a real model through it."""
    monkeypatch.setattr(get_settings().agent, "clarify_in_answer", "off")


@pytest.fixture(autouse=True)
def _no_waiting_requests_in_the_database(monkeypatch):
    """The action tools read and finish their waiting request in Postgres
    (drafts/awaiting.recall / done); in tests nothing is waiting unless a
    test says so."""
    async def recall(user_id, tool):
        return {}

    async def done(user_id, tool):
        return None

    monkeypatch.setattr(awaiting, "recall", recall)
    monkeypatch.setattr(awaiting, "done", done)
