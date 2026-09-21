"""Covers connectors/retry.py's per-service project-wide rate limiting -
Gmail and Calendar are separate, independently-quota'd Google project
budgets, so a call for one must never pace against the other's limiter.
"""
from wi_ingestion.connectors import retry as retry_module


def test_gmail_and_calendar_get_independent_project_rate_limiters():
    gmail_limiter = retry_module._project_rate_limiter_for("gmail")
    calendar_limiter = retry_module._project_rate_limiter_for("calendar")

    assert gmail_limiter is not calendar_limiter
    # Same service name always resolves to the same shared instance -
    # that's what makes it "project-wide" rather than per-call.
    assert retry_module._project_rate_limiter_for("gmail") is gmail_limiter


def test_unrecognized_service_gets_a_limiter_not_no_limiter():
    # A future/unwired service (e.g. "drive") should still be paced by
    # something rather than silently having no project-wide ceiling at all.
    limiter = retry_module._project_rate_limiter_for("drive")
    assert limiter is not None
    assert retry_module._project_rate_limiter_for("drive") is limiter


async def test_call_with_retry_paces_against_the_named_services_limiter(monkeypatch):
    waited_services = []

    class _RecordingLimiter:
        def __init__(self, name):
            self._name = name

        async def wait(self):
            waited_services.append(self._name)

    monkeypatch.setitem(
        retry_module._project_rate_limiters, "gmail", _RecordingLimiter("gmail")
    )
    monkeypatch.setitem(
        retry_module._project_rate_limiters, "calendar", _RecordingLimiter("calendar")
    )

    async def noop_wait():
        pass

    per_connector_limiter = type("L", (), {"wait": staticmethod(noop_wait)})()

    await retry_module.call_with_retry(
        lambda: "ok",
        max_retries=0,
        backoff_base=2.0,
        max_backoff=1.0,
        rate_limiter=per_connector_limiter,
        description="test",
        service="calendar",
    )

    assert waited_services == ["calendar"]
