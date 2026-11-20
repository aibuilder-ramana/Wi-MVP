"""Scheduled tasks (kind "task"): at the time, the worker asks wi-super-root
to run the agent with the task's text instead of sending a reminder."""
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest

from wi_meta import Rejected, Sent, Unknown
from wi_nudges import delivery, presentation
from wi_nudges import repository as repo

from .conftest import FakeSender
from .helpers import NOW, at, get_occurrence_row, make_nudge, occurrences

DUE = at(minutes=-1)


# --- no database ------------------------------------------------------------------

def test_a_task_is_confirmed_as_scheduled_work_not_a_reminder():
    text = presentation.created_text("tell me what needs my attention", "tomorrow at 8:00 AM", None, [], kind="task")
    assert text == 'Scheduled - tomorrow at 8:00 AM, I\'ll do this and send you the result: "tell me what needs my attention".'
    assert presentation.created_text("call Mom", "tomorrow at 8:00 AM", None, []).startswith("Reminder set")


def _response(status, body=None):
    return SimpleNamespace(status_code=status, json=lambda: body or {}, text="err")


@pytest.mark.parametrize("outcome,expected", [
    (_response(200, {"status": "sent"}), Sent("agent:a1")),
    (_response(404), Rejected(404, "agent_rejected", "err", False)),        # e.g. no WhatsApp number
    (_response(500), Unknown("agent_http_500")),                            # may have run: never resent
    (httpx.ReadTimeout("slow"), Unknown("agent_timeout")),
    (httpx.ConnectError("down"), Rejected(None, "agent_unreachable", "down", True)),  # nothing ran: retry
])
def test_the_agent_call_maps_to_the_usual_send_results(monkeypatch, outcome, expected):
    seen = []

    def post(url, json, headers, timeout):
        seen.append((url, json))
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(httpx, "post", post)
    plan = {"user_id": "u1", "prompt": "summarize my unread emails", "attempt_id": "a1"}
    assert delivery.run_agent_task(plan) == expected
    [(url, body)] = seen
    assert url.endswith("/internal/agent/run")
    assert body == {"user_id": "u1", "prompt": "summarize my unread emails", "run_id": "a1"}


# --- with the database ------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_due_task_runs_the_agent_instead_of_sending_a_reminder(db, make_user, monkeypatch):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, "tell me what needs my attention", due=DUE, kind="task")
    runs = []
    monkeypatch.setattr(delivery, "run_agent_task", lambda plan: runs.append(plan) or Sent("wamid.agent"))
    sender = FakeSender()
    stats = await delivery.run_once(sender, "w1", NOW)
    assert sender.calls == [] and stats.sent == 1
    [plan] = runs
    assert plan["prompt"] == "tell me what needs my attention" and plan["user_id"] == str(user_id)
    row = await get_occurrence_row(db, occ)
    assert row.fire_count == 1 and row.next_fire_at is None
    async with db.session() as session:
        [attempt] = await repo.attempts_for(session, occ)
    assert (attempt.state, attempt.wamid) == ("SENT", "wamid.agent")


@pytest.mark.asyncio
async def test_an_uncertain_run_is_never_repeated(db, make_user, monkeypatch):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, "summarize my unread emails", due=DUE, kind="task")
    runs = []
    monkeypatch.setattr(delivery, "run_agent_task", lambda plan: runs.append(plan) or Unknown("agent_timeout"))
    await delivery.run_once(FakeSender(), "w1", NOW)
    await delivery.run_once(FakeSender(), "w1", at(minutes=5))
    assert len(runs) == 1
    assert (await get_occurrence_row(db, occ)).not_delivered_reason == "unknown"


@pytest.mark.asyncio
async def test_a_recurring_task_queues_its_next_run(db, make_user, monkeypatch):
    user_id, _ = await make_user()
    weekly = {"freq": "weekly", "interval": 1, "byday": [3]}                 # Thursday
    await make_nudge(db, user_id, "list my meetings next week", due=at(hours=-24 * 7 - 1), kind="task", recurrence=weekly)
    runs = []
    monkeypatch.setattr(delivery, "run_agent_task", lambda plan: runs.append(plan) or Sent("wamid.agent"))
    await delivery.run_once(FakeSender(), "w1", at(hours=-24 * 7))
    rows = await occurrences(db, user_id)
    assert [o.state for o, _ in rows] == ["OPEN", "SCHEDULED"] and rows[1][0].due_at == rows[0][0].due_at + timedelta(days=7)
    await delivery.run_once(FakeSender(), "w1", rows[1][0].due_at + timedelta(minutes=1))
    assert len(runs) == 2


@pytest.mark.asyncio
async def test_outside_the_24h_window_a_task_is_held_like_a_reminder(db, make_user, monkeypatch):
    user_id, _ = await make_user(window_open=False)
    _, occ = await make_nudge(db, user_id, "brief me on today", due=DUE, kind="task")
    runs = []
    monkeypatch.setattr(delivery, "run_agent_task", lambda plan: runs.append(plan) or Sent("x"))
    await delivery.run_once(FakeSender(), "w1", NOW)
    assert runs == []
    assert (await get_occurrence_row(db, occ)).not_delivered_reason == "template_unavailable"


async def test_a_cloud_task_runs_a_scheduled_task_once_even_if_delivered_twice(db, make_user, monkeypatch):
    """The Cloud Tasks path: the fire endpoint's fire_occurrence, not the worker."""
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, "tell me what needs my attention", due=DUE, kind="task")
    runs = []
    monkeypatch.setattr(delivery, "run_agent_task", lambda plan: runs.append(plan) or Sent("wamid.agent"))
    assert await delivery.fire_occurrence(FakeSender(), occ, NOW) == "sent"
    assert await delivery.fire_occurrence(FakeSender(), occ, NOW) == "not_due"
    assert len(runs) == 1 and runs[0]["prompt"] == "tell me what needs my attention"
