"""Reminders on Google Cloud Tasks: the request Google gets, both regions, a
task per schedule recorded on the row, old tasks deleted, the reconcile job
(never sends) repairing whatever is missing, and firing exactly once."""
import base64
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import update

from llm_gateway.telemetry import testing
from wi_common.db.models import NudgeOccurrence
from wi_nudges import cloud_tasks, delivery, lifecycle, scheduling
from wi_nudges import repository as repo
from wi_nudges.config import get_config

from .conftest import FakeSender
from .helpers import NOW, at, get_occurrence_row, make_nudge

WEST1 = "projects/p/locations/europe-west1/queues/wi-nudges"
WEST3 = "projects/p/locations/europe-west3/queues/wi-nudges"
FIRE_URL = "https://wi-super-root.example/internal/nudges/fire"
INVOKER = "wi-nudges-tasks@p.iam.gserviceaccount.com"


def _configure(monkeypatch) -> None:
    cfg = get_config()
    monkeypatch.setattr(cfg, "cloud_tasks_queue", f"{WEST1},{WEST3}")
    monkeypatch.setattr(cfg, "cloud_tasks_fire_url", FIRE_URL)
    monkeypatch.setattr(cfg, "cloud_tasks_invoker", INVOKER)
    monkeypatch.setattr(cfg, "cloud_tasks_credentials", SecretStr('{"type": "service_account"}'))


class FakeGoogle:
    """Stands in for schedule_fire / delete_fire."""

    def __init__(self) -> None:
        self.scheduled: list[tuple[uuid.UUID, datetime, str]] = []
        self.deleted: list[tuple[uuid.UUID, str]] = []
        self.answer = "scheduled"

    async def schedule_fire(self, occurrence_id, fire_at, key, **_):
        self.scheduled.append((occurrence_id, fire_at, key))
        return self.answer

    async def delete_fire(self, occurrence_id, key, **_):
        self.deleted.append((occurrence_id, key))


@pytest.fixture
def google(monkeypatch):
    _configure(monkeypatch)
    fake = FakeGoogle()
    monkeypatch.setattr(cloud_tasks, "schedule_fire", fake.schedule_fire)
    monkeypatch.setattr(cloud_tasks, "delete_fire", fake.delete_fire)
    assert scheduling.install()
    yield fake
    scheduling.uninstall()


def key(version: int, when: datetime) -> str:
    return cloud_tasks.task_key(version, when)


async def stored_key(db, occurrence_id):
    return (await get_occurrence_row(db, occurrence_id)).cloud_task_key


# --- the request Google receives ------------------------------------------------

def test_the_task_calls_the_fire_url_signed_as_the_invoker(monkeypatch):
    _configure(monkeypatch)
    occurrence_id = uuid.uuid4()
    fire_at = datetime(2026, 11, 21, 9, 30, tzinfo=UTC)
    task = cloud_tasks.task_body(WEST3, occurrence_id, "3-1795253400", fire_at)["task"]
    assert task["name"] == f"{WEST3}/tasks/occ-{occurrence_id.hex}-3-1795253400"
    assert (task["scheduleTime"], task["dispatchDeadline"]) == ("2026-11-21T09:30:00Z", "120s")
    request = task["httpRequest"]
    assert (request["httpMethod"], request["url"]) == ("POST", FIRE_URL)
    assert request["oidcToken"] == {"serviceAccountEmail": INVOKER, "audience": FIRE_URL}
    assert json.loads(base64.b64decode(request["body"])) == {"occurrence_id": str(occurrence_id)}


def test_a_new_version_of_the_same_time_is_a_new_task_name():
    """Google blocks reusing an executed task's name; a reminder moved away
    and back to the same time has a higher version, so a new name."""
    occurrence_id, t = uuid.uuid4(), datetime(2026, 11, 21, 9, 30, tzinfo=UTC)
    assert cloud_tasks.task_id(occurrence_id, key(1, t)) == cloud_tasks.task_id(occurrence_id, key(1, t))
    assert cloud_tasks.task_id(occurrence_id, key(1, t)) != cloud_tasks.task_id(occurrence_id, key(2, t))


@pytest.mark.parametrize("answers,outcome", [
    ((200, 200), "scheduled"),
    ((409, 200), "scheduled"),          # already in one region: still fully scheduled
    ((200, 503), "partial"),            # one region down: the other still fires; reconcile retries
    ((500, 503), "failed"),
])
async def test_every_task_goes_to_both_regions(monkeypatch, answers, outcome):
    _configure(monkeypatch)
    monkeypatch.setattr(cloud_tasks, "_access_token", lambda: "token")
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(answers[len(calls) - 1], json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await cloud_tasks.schedule_fire(uuid.uuid4(), NOW, "1-1", client=client) == outcome
    assert calls == [f"https://cloudtasks.googleapis.com/v2/{q}/tasks" for q in (WEST1, WEST3)]


async def test_an_unreachable_google_is_a_failure_not_an_exception(monkeypatch):
    _configure(monkeypatch)

    def no_token():
        raise OSError("no network")

    monkeypatch.setattr(cloud_tasks, "_access_token", no_token)
    assert await cloud_tasks.schedule_fire(uuid.uuid4(), NOW, "1-1") == "failed"
    await cloud_tasks.delete_fire(uuid.uuid4(), "1-1")       # never raises either


async def test_deleting_a_task_that_already_ran_is_fine(monkeypatch):
    _configure(monkeypatch)
    monkeypatch.setattr(cloud_tasks, "_access_token", lambda: "token")
    testing.start_metrics()
    before = testing.metric_value("wi.nudges.task_deletes", outcome="gone")
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(404))) as client:
        await cloud_tasks.delete_fire(uuid.uuid4(), "1-1", client=client)
    assert testing.metric_value("wi.nudges.task_deletes", outcome="gone") == before + 2


# --- the commit hook -------------------------------------------------------------

async def test_a_new_reminder_gets_its_task_and_the_row_records_it(db, make_user, google):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=3))
    await scheduling.drain()
    version = (await get_occurrence_row(db, occ)).version
    assert google.scheduled == [(occ, at(hours=3), key(version, at(hours=3)))]
    assert await stored_key(db, occ) == key(version, at(hours=3))


async def test_rescheduling_makes_the_new_task_and_deletes_the_old(db, make_user, google):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=3))
    await scheduling.drain()
    old = await stored_key(db, occ)
    async with db.session() as session:
        occurrence, _ = await repo.get_occurrence(session, occ, for_update=True)
        lifecycle.reschedule_occurrence(session, occurrence, at(hours=5).replace(tzinfo=None), at(hours=5), "user")
    await scheduling.drain()
    new = await stored_key(db, occ)
    assert google.scheduled[-1] == (occ, at(hours=5), new) and new != old
    assert google.deleted == [(occ, old)]


async def test_cancelling_before_it_fires_deletes_its_task(db, make_user, google):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=3))
    await scheduling.drain()
    old = await stored_key(db, occ)
    async with db.session() as session:
        occurrence, _ = await repo.get_occurrence(session, occ, for_update=True)
        occurrence.state, occurrence.next_fire_at = "CANCELLED", None
    await scheduling.drain()
    assert google.deleted == [(occ, old)]


async def test_firing_does_not_delete_the_task_that_is_running(db, make_user, google):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(minutes=-1))
    await scheduling.drain()
    assert await delivery.fire_occurrence(FakeSender(), occ, NOW) == "sent"
    await scheduling.drain()
    assert google.deleted == []


async def test_a_rolled_back_change_touches_no_task(db, make_user, google):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=3))
    await scheduling.drain()
    google.scheduled.clear()
    with pytest.raises(RuntimeError):
        async with db.session() as session:
            occurrence, _ = await repo.get_occurrence(session, occ, for_update=True)
            occurrence.next_fire_at = at(hours=7)
            await session.flush()
            raise RuntimeError("abort")
    await scheduling.drain()
    assert google.scheduled == [] and google.deleted == []


async def test_a_reminder_beyond_30_days_waits_for_reconcile(db, make_user, google):
    """Google refuses tasks more than 30 days ahead."""
    user_id, _ = await make_user()
    far = datetime.now(UTC).replace(microsecond=0) + timedelta(days=45)
    _, occ = await make_nudge(db, user_id, due=far)
    await scheduling.drain()
    assert google.scheduled == [] and await stored_key(db, occ) is None
    await scheduling.reconcile(now=far - timedelta(days=35))      # 35 days before: beyond the 29-day window
    assert google.scheduled == []
    await scheduling.reconcile(now=far - timedelta(days=28))      # now within the window
    assert [(o, t) for o, t, _ in google.scheduled] == [(occ, far)] and await stored_key(db, occ) is not None


async def test_a_failed_create_leaves_no_key_and_reconcile_retries(db, make_user, google):
    user_id, _ = await make_user()
    google.answer = "partial"                                       # one region was down
    _, occ = await make_nudge(db, user_id, due=at(hours=3))
    await scheduling.drain()
    assert await stored_key(db, occ) is None
    google.answer = "scheduled"
    result = await scheduling.reconcile(now=NOW)
    assert result["missing"] == 1 and await stored_key(db, occ) is not None


# --- reconcile -------------------------------------------------------------------

async def test_reconcile_leaves_reminders_that_already_have_their_task(db, make_user, google):
    user_id, _ = await make_user()
    await make_nudge(db, user_id, due=at(hours=3))
    await scheduling.drain()
    google.scheduled.clear()
    assert await scheduling.reconcile(now=NOW) == {"reaped": 0, "missing": 0, "overdue": 0}
    assert google.scheduled == []


async def test_a_reminder_whose_task_was_lost_gets_a_new_one_due_now_and_is_never_sent_by_reconcile(
    db, make_user, google,
):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(minutes=-10))
    await scheduling.drain()                        # had a task; Google gave up on it
    google.scheduled.clear()
    result = await scheduling.reconcile(now=NOW)
    assert result["overdue"] == 1
    [(scheduled_occ, fire_at, repair_key)] = google.scheduled
    assert (scheduled_occ, fire_at) == (occ, NOW) and "-r" in repair_key
    assert (await get_occurrence_row(db, occ)).state == "SCHEDULED"      # reconcile sent nothing


async def test_two_reconcile_runs_in_the_same_minute_make_one_repair_task(db, make_user, google):
    user_id, _ = await make_user()
    await make_nudge(db, user_id, due=at(minutes=-10))
    await scheduling.drain()
    google.scheduled.clear()
    await scheduling.reconcile(now=NOW)                                  # e.g. old and new worker mid-redeploy
    await scheduling.reconcile(now=NOW + timedelta(seconds=20))
    assert len({k for _, _, k in google.scheduled}) == 1        # same name: Google keeps one


async def test_a_reminder_being_sent_is_not_given_another_task(db, make_user, google):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(minutes=-10))
    await scheduling.drain()
    google.scheduled.clear()
    async with db.session() as session:
        await session.execute(update(NudgeOccurrence).where(NudgeOccurrence.id == occ).values(
            claimed_by="cloud-task:x", lease_until=NOW + timedelta(seconds=90)))
    assert (await scheduling.reconcile(now=NOW))["overdue"] == 0


# --- firing ----------------------------------------------------------------------

async def test_a_task_sends_a_due_reminder_exactly_once(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(minutes=-1))
    sender = FakeSender()
    assert await delivery.fire_occurrence(sender, occ, NOW) == "sent"
    assert await delivery.fire_occurrence(sender, occ, NOW) == "not_due"    # the other region's task
    assert len(sender.calls) == 1
    assert (await get_occurrence_row(db, occ)).state == "OPEN"


async def test_a_stale_task_for_a_moved_reminder_does_nothing(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=2))
    sender = FakeSender()
    assert await delivery.fire_occurrence(sender, occ, NOW) == "not_due"
    assert sender.calls == []


async def test_while_delivery_is_paused_a_task_leaves_the_reminder_due(db, make_user, monkeypatch):
    from wi_common.config import get_settings

    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(minutes=-1))
    monkeypatch.setattr(get_settings().feature_flags, "nudges_delivery_enabled", False)
    sender = FakeSender()
    assert await delivery.fire_occurrence(sender, occ, NOW) == "paused"
    assert sender.calls == [] and (await get_occurrence_row(db, occ)).next_fire_at == at(minutes=-1)


async def test_a_repeating_reminder_gets_a_task_for_its_next_occurrence_when_one_fires(db, make_user, google):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(minutes=-1), recurrence={"freq": "daily", "interval": 1})
    await scheduling.drain()
    google.scheduled.clear()
    assert await delivery.fire_occurrence(FakeSender(), occ, NOW) == "sent"
    await scheduling.drain()
    [(next_occ, fire_at, _)] = google.scheduled
    assert next_occ != occ and fire_at == at(minutes=-1) + timedelta(days=1)
