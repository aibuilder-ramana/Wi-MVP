"""Cloud Tasks scheduling: the task request Google gets, the commit hook that
creates a task for every new fire time, firing exactly once whatever the
task does, and the worker's sweep for anything a task missed."""
import base64
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import update

from llm_gateway.telemetry import testing
from wi_common.db.models import NudgeOccurrence
from wi_nudges import cloud_tasks, delivery, lifecycle, scheduling
from wi_nudges import repository as repo
from wi_nudges.config import get_config

from .conftest import FakeSender
from .helpers import NOW, at, get_occurrence_row, make_nudge

QUEUE = "projects/p/locations/europe-west1/queues/wi-nudges"
FIRE_URL = "https://wi-super-root.example/internal/nudges/fire"
INVOKER = "wi-nudges-tasks@p.iam.gserviceaccount.com"


@pytest.fixture
def cloud(monkeypatch):
    """Cloud Tasks configured; task creation recorded instead of sent."""
    cfg = get_config()
    monkeypatch.setattr(cfg, "cloud_tasks_queue", QUEUE)
    monkeypatch.setattr(cfg, "cloud_tasks_fire_url", FIRE_URL)
    monkeypatch.setattr(cfg, "cloud_tasks_invoker", INVOKER)
    monkeypatch.setattr(cfg, "cloud_tasks_credentials", __import__("pydantic").SecretStr('{"type": "service_account"}'))
    scheduled: list[tuple[uuid.UUID, datetime]] = []

    async def record(occurrence_id, fire_at, **_):
        scheduled.append((occurrence_id, fire_at))
        return "scheduled"

    monkeypatch.setattr(cloud_tasks, "schedule_fire", record)
    assert scheduling.install()
    yield scheduled
    scheduling.uninstall()


# --- the request Google receives ------------------------------------------------

def test_the_task_calls_the_fire_url_signed_as_the_invoker(cloud):
    occurrence_id = uuid.uuid4()
    fire_at = datetime(2026, 11, 21, 9, 30, tzinfo=UTC)
    task = cloud_tasks.task_body(occurrence_id, fire_at)["task"]
    assert task["name"] == f"{QUEUE}/tasks/occ-{occurrence_id.hex}-{int(fire_at.timestamp())}"
    assert task["scheduleTime"] == "2026-11-21T09:30:00Z"
    request = task["httpRequest"]
    assert (request["httpMethod"], request["url"]) == ("POST", FIRE_URL)
    assert request["oidcToken"] == {"serviceAccountEmail": INVOKER, "audience": FIRE_URL}
    assert json.loads(base64.b64decode(request["body"])) == {"occurrence_id": str(occurrence_id)}


def test_the_same_schedule_is_one_task_and_a_new_time_is_another():
    occurrence_id = uuid.uuid4()
    t = datetime(2026, 11, 21, 9, 30, tzinfo=UTC)
    assert cloud_tasks.task_id(occurrence_id, t) == cloud_tasks.task_id(occurrence_id, t)
    assert cloud_tasks.task_id(occurrence_id, t) != cloud_tasks.task_id(occurrence_id, t + timedelta(minutes=10))


@pytest.mark.parametrize("status,outcome", [(200, "scheduled"), (409, "exists"), (403, "failed"), (500, "failed")])
async def test_google_answers_map_to_an_outcome_and_never_raise(monkeypatch, status, outcome):
    cfg = get_config()
    monkeypatch.setattr(cfg, "cloud_tasks_queue", QUEUE)
    monkeypatch.setattr(cloud_tasks, "_access_token", lambda: "token")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"] = str(request.url), request.headers["authorization"]
        return httpx.Response(status, json={})

    testing.start_metrics()
    before = testing.metric_value("wi.nudges.schedules", outcome=outcome)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await cloud_tasks.schedule_fire(uuid.uuid4(), NOW, client=client) == outcome
    assert seen == {"url": f"https://cloudtasks.googleapis.com/v2/{QUEUE}/tasks", "auth": "Bearer token"}
    assert testing.metric_value("wi.nudges.schedules", outcome=outcome) == before + 1


async def test_an_unreachable_google_is_a_failure_not_an_exception(monkeypatch):
    def no_token():
        raise OSError("no network")

    monkeypatch.setattr(cloud_tasks, "_access_token", no_token)
    assert await cloud_tasks.schedule_fire(uuid.uuid4(), NOW) == "failed"


# --- the commit hook -------------------------------------------------------------

async def test_a_new_reminder_gets_a_task_at_its_time_once_committed(db, make_user, cloud):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=3))
    await scheduling.drain()
    assert cloud == [(occ, at(hours=3))]


async def test_rescheduling_schedules_the_new_time(db, make_user, cloud):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=3))
    await scheduling.drain()
    async with db.session() as session:
        occurrence, _ = await repo.get_occurrence(session, occ, for_update=True)
        lifecycle.reschedule_occurrence(session, occurrence, at(hours=5).replace(tzinfo=None), at(hours=5), "user")
    await scheduling.drain()
    assert cloud[-1] == (occ, at(hours=5))


async def test_snoozing_a_fired_reminder_schedules_the_snooze_time(db, make_user, cloud):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(minutes=-1))
    await delivery.run_once(FakeSender(), "w1", NOW)               # fired: OPEN, no fire time
    await scheduling.drain()
    cloud.clear()
    async with db.session() as session:
        occurrence, _ = await repo.get_occurrence(session, occ, for_update=True)
        lifecycle.snooze_occurrence(session, occurrence, at(hours=1), "user")
    await scheduling.drain()
    assert cloud == [(occ, at(hours=1))]


async def test_a_rolled_back_change_schedules_nothing(db, make_user, cloud):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=3))
    await scheduling.drain()
    cloud.clear()
    with pytest.raises(RuntimeError):
        async with db.session() as session:
            occurrence, _ = await repo.get_occurrence(session, occ, for_update=True)
            occurrence.next_fire_at = at(hours=7)
            await session.flush()
            raise RuntimeError("abort")
    await scheduling.drain()
    assert cloud == []


async def test_clearing_a_fire_time_schedules_nothing(db, make_user, cloud):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=3))
    await scheduling.drain()
    cloud.clear()
    async with db.session() as session:
        occurrence, _ = await repo.get_occurrence(session, occ, for_update=True)
        occurrence.next_fire_at = None
    await scheduling.drain()
    assert cloud == []


# --- firing ----------------------------------------------------------------------

async def test_a_task_sends_a_due_reminder_exactly_once(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(minutes=-1))
    sender = FakeSender()
    assert await delivery.fire_occurrence(sender, occ, NOW) == "sent"
    assert await delivery.fire_occurrence(sender, occ, NOW) == "not_due"    # Cloud Tasks delivered it twice
    assert len(sender.calls) == 1
    assert (await get_occurrence_row(db, occ)).state == "OPEN"


async def test_a_stale_task_for_a_moved_reminder_does_nothing(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=2))        # moved later than the task's time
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


# --- the sweep -------------------------------------------------------------------

async def test_the_sweep_leaves_recent_reminders_to_their_tasks(db, make_user):
    user_id, _ = await make_user()
    _, recent = await make_nudge(db, user_id, "recent", due=at(minutes=-1))
    _, missed = await make_nudge(db, user_id, "missed", due=at(minutes=-10))
    sender = FakeSender()
    stats = await delivery.run_once(sender, "sweeper", NOW, grace_seconds=120)
    assert stats.claimed == 1
    assert (await get_occurrence_row(db, missed)).state == "OPEN"
    assert (await get_occurrence_row(db, recent)).state == "SCHEDULED"


async def test_a_reminder_being_sent_by_the_sweep_is_not_sent_again_by_its_task(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(minutes=-10))
    async with db.session() as session:
        await session.execute(update(NudgeOccurrence).where(NudgeOccurrence.id == occ).values(
            claimed_by="sweeper", lease_until=NOW + timedelta(seconds=90)))
    assert await delivery.fire_occurrence(FakeSender(), occ, NOW) == "not_due"


async def test_the_startup_backfill_schedules_every_reminder_still_to_fire(db, make_user, cloud):
    user_id, _ = await make_user()
    scheduling.uninstall()                                   # reminders made before Cloud Tasks was on
    _, later = await make_nudge(db, user_id, "later", due=at(hours=3))
    _, fired = await make_nudge(db, user_id, "fired", due=at(minutes=-1))
    await delivery.run_once(FakeSender(), "w1", NOW)        # fired is OPEN now: nothing left to fire
    cloud.clear()
    assert await scheduling.backfill() == 1
    assert cloud == [(later, at(hours=3))]
