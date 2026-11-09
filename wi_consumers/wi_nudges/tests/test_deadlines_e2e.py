"""The whole path in one test: a Kafka message body -> the shared consumer
glue -> intake -> the sender -> the user's typed yes -> the private reminder
firing the day before. Plus the worker wiring around it."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from wi_common.events import log as event_log
from wi_common.config import get_settings
from wi_common.db.models import NudgePreference
from wi_nudges import delivery, ingestion_consumer, service, worker
from wi_nudges.deadlines import intake, sender as dl

from .conftest import FakeSender
from .deadline_helpers import FakeLlm, add_email, only_row, rows
from .helpers import NOW

pytestmark = pytest.mark.asyncio


@pytest.fixture
def live(monkeypatch):
    def turn_on(*phones, send=True):
        flags = get_settings().feature_flags
        monkeypatch.setattr(flags, "nudges_deadlines_enabled", True)
        monkeypatch.setattr(flags, "nudges_deadlines_phone_allowlist", ",".join(phones))
        monkeypatch.setattr(flags, "nudges_deadlines_send_enabled", send)
    return turn_on


def kafka_body(event) -> dict:
    """Exactly what the outbox relay publishes (wi_common.events.log._event_to_json)."""
    return {
        "id": event.id, "user_id": str(event.user_id), "source_type": event.source_type, "source_id": str(event.source_id),
        "content_location": event.content_location, "content_hash": event.content_hash,
        "created_at": NOW.isoformat(),
    }


async def test_from_a_kafka_message_to_a_reminder_that_fires_privately(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone)
    event = await add_email(db, user_id)

    class Storage:
        async def get_text(self, location):
            assert location == event.content_location          # the body comes from S3, by location
            return event.content

    monkeypatch.setattr(event_log, "get_cold_storage", lambda: Storage())
    llm = FakeLlm()
    process = event_log.with_content(intake.make_handler(llm, "test-model", clock=lambda: NOW))
    # The consumer round-trips the body through JSON, as Kafka does.
    await process(json.loads(json.dumps(kafka_body(event))))
    assert len(llm.calls) == 1 and (await only_row(db)).status == "PENDING"

    sender = FakeSender()
    await dl.run_once(sender, "w1", NOW)
    assert [c[0] for c in sender.calls] == ["text"] and "Reply YES or NO" in sender.calls[0][2]

    answer = await service.handle_deadline_reply(user_id, phone, "Yes", "wamid.in.1", NOW + timedelta(minutes=5))
    assert answer.text == "Done. I'll remind you on Friday, November 13 at 9:00 AM."

    fire_time = datetime(2026, 11, 13, 17, 0, 10, tzinfo=timezone.utc)
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = fire_time
    reminders = FakeSender()
    assert (await delivery.run_once(reminders, "w1", fire_time)).sent == 1
    assert reminders.calls[0][2] == "You have a reminder from Wi. Tap Ask Wi to see it."

    # And the provider's follow-up emails over the next fortnight change nothing.
    for index in range(4):
        later = await add_email(db, user_id, thread_id=f"reminder-{index}")
        await intake.handle(later, later.content, llm, "m", NOW + timedelta(days=index + 1))
    assert [r.status for r in await rows(db)] == ["ACCEPTED"] + ["SUPPRESSED"] * 4
    await dl.run_once(sender, "w1", NOW + timedelta(days=3))
    assert len(sender.calls) == 1


async def test_the_declined_path_ends_quietly(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    event = await add_email(db, user_id)
    await intake.handle(event, event.content, FakeLlm(), "m", NOW)
    await dl.run_once(FakeSender(), "w1", NOW)
    assert (await service.handle_deadline_reply(user_id, phone, "no", "wamid.in.1", NOW)).text == "Okay, no reminder."
    sender = FakeSender()
    await dl.run_once(sender, "w1", NOW + timedelta(days=2))
    assert sender.calls == [] and (await only_row(db)).status == "DECLINED"


# ----------------------------------------------------------- worker wiring

async def test_the_consumer_does_nothing_while_its_flag_is_off(monkeypatch):
    started = []

    async def loop(*args, **kwargs):
        started.append(args)

    monkeypatch.setattr(ingestion_consumer, "run_kafka_consumer_loop", loop)
    monkeypatch.setattr(get_settings().feature_flags, "nudges_ingestion_consumer_enabled", False)
    await ingestion_consumer.run()
    assert started == []


async def test_the_consumer_subscribes_to_gmail_events_in_the_wi_nudges_group(monkeypatch):
    started = []

    async def loop(topic, group, process_fn, source_types=None, stop=None):
        started.append((topic, group, source_types))

    monkeypatch.setattr(ingestion_consumer, "run_kafka_consumer_loop", loop)
    monkeypatch.setattr(get_settings().feature_flags, "nudges_ingestion_consumer_enabled", True)
    await ingestion_consumer.run(llm_complete=FakeLlm())
    assert started == [("ingestion-events", "wi_nudges", ["GMAIL_MESSAGE"])]


async def test_the_deadline_loop_runs_a_pass_survives_an_error_and_stops_on_request(db, monkeypatch):
    passes = []

    async def flaky_pass(sender, worker_id, now=None):
        passes.append(worker_id)
        if len(passes) == 1:
            raise RuntimeError("transient")
        return dl.SendStats()

    monkeypatch.setattr(worker.deadline_sender, "run_once", flaky_pass)
    monkeypatch.setattr(worker.get_config(), "poll_interval_seconds", 0.01)
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run_deadlines_forever(object(), stop, "w-test"))
    for _ in range(100):
        if len(passes) >= 3:
            break
        await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(task, 2)
    assert len(passes) >= 3 and set(passes) == {"w-test"}


async def test_the_deadline_loop_purges_old_rows_on_its_first_pass(db, monkeypatch):
    purged = []

    async def purge():
        purged.append(1)
        return 2

    async def quiet(sender, worker_id, now=None):
        return dl.SendStats()

    monkeypatch.setattr(worker.deadline_sender, "run_once", quiet)
    monkeypatch.setattr(worker.deadline_sender, "purge", purge)
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run_deadlines_forever(object(), stop, "w"))
    await asyncio.sleep(0.05)
    stop.set()
    await asyncio.wait_for(task, 2)
    assert purged == [1]


async def test_metrics_report_the_suggestion_counts(db, make_user, live):
    from wi_nudges import metrics

    user_id, phone = await make_user()
    live(phone)
    for index in range(3):
        event = await add_email(db, user_id, thread_id=f"t{index}")
        await intake.handle(event, event.content, FakeLlm(), "m", NOW)
    await dl.run_once(FakeSender(), "w1", NOW)
    async with db.session() as session:
        report = await metrics.collect(session, NOW - timedelta(hours=1), NOW)
    assert report["deadline_suggestions"] == {"OPEN/SENT": 1, "SUPPRESSED/NOT_SENT": 2}
    assert report["deadline_suppressed"] == {"same_deadline": 2} and report["deadline_unknown_outcome"] == 0


async def test_the_unknown_outcome_count_respects_the_requested_window(db, make_user, live):
    from wi_nudges import metrics

    user_id, phone = await make_user()
    live(phone)
    event = await add_email(db, user_id)
    await intake.handle(event, event.content, FakeLlm(), "m", NOW)
    from wi_meta import Unknown
    await dl.run_once(FakeSender([Unknown("ReadTimeout")]), "w1", NOW)
    async with db.session() as session:
        recent = await metrics.collect(session, NOW - timedelta(hours=24), NOW)
        later = await metrics.collect(session, NOW + timedelta(hours=1), NOW + timedelta(days=2))
    assert recent["deadline_unknown_outcome"] == 1 and later["deadline_unknown_outcome"] == 0


async def test_the_funnel_is_reported_per_requested_window(db, make_user, live):
    from wi_nudges import metrics

    user_id, phone = await make_user()
    live(phone)
    event = await add_email(db, user_id)
    await intake.handle(event, event.content, FakeLlm(), "m", NOW)
    later = await add_email(db, user_id, thread_id="other")
    await intake.handle(later, later.content, FakeLlm(), "m", NOW + timedelta(days=3))
    async with db.session() as session:
        everything = await metrics.collect(session, NOW - timedelta(days=1), NOW + timedelta(days=4))
        just_day_three = await metrics.collect(session, NOW + timedelta(days=2), NOW + timedelta(days=4))
    assert everything["deadline_funnel"] == {"stored": 1, "same_deadline": 1}
    assert just_day_three["deadline_funnel"] == {"same_deadline": 1}


async def test_the_deadline_loop_touches_nothing_while_the_plumbing_is_off(db, monkeypatch):
    """A build deployed before its migration, with the feature flags off, must be completely inert."""
    purged = []

    async def purge():
        purged.append(1)
        return 0

    monkeypatch.setattr(worker.deadline_sender, "purge", purge)
    monkeypatch.setattr(get_settings().feature_flags, "nudges_plumbing_enabled", False)
    monkeypatch.setattr(worker.get_config(), "poll_interval_seconds", 0.01)
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run_deadlines_forever(object(), stop, "w"))
    await asyncio.sleep(0.05)
    stop.set()
    await asyncio.wait_for(task, 2)
    assert purged == []
