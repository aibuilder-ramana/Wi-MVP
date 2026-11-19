"""The delivery worker: claiming, sending, retry/quarantine policy, crash
recovery, windows, statuses, pause and opt-out."""
import asyncio
from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from wi_common.db.models import NudgePreference, NudgeStatusEvent
from wi_meta import Rejected, Sent, Unknown
from wi_nudges import delivery, payloads, service
from wi_nudges import repository as repo
from wi_nudges.config import get_config

from .conftest import FakeSender
from .helpers import NOW, at, get_occurrence_row, make_nudge, occurrences, set_occurrence

pytestmark = pytest.mark.asyncio
DUE = at(minutes=-1)


async def attempts(db, occurrence_id):
    async with db.session() as session:
        return await repo.attempts_for(session, occurrence_id)


async def test_a_due_reminder_is_sent_in_the_session_window_and_stays_open(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom", due=DUE)
    sender = FakeSender()
    stats = await delivery.run_once(sender, "w1", NOW)
    kind, to, body, buttons = sender.calls[0]
    assert (stats.claimed, stats.sent) == (1, 1) and kind == "session"
    assert to == phone.lstrip("+") and body == "⏰ Reminder: call Mom"
    assert [b["title"] for b in buttons] == ["Done", "Snooze", "Ask Wi"]
    assert all(payloads.decode(b["id"]).id == str(occ) for b in buttons)
    row = await get_occurrence_row(db, occ)
    assert (row.state, row.fire_count, row.next_fire_at, row.claimed_by) == ("OPEN", 1, None, None)
    [attempt] = await attempts(db, occ)
    assert (attempt.state, attempt.channel, attempt.wamid) == ("SENT", "session", "wamid.1")


async def test_a_fired_reminder_remains_open_without_a_response(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=DUE)
    await delivery.run_once(FakeSender(), "w1", NOW)
    await delivery.run_once(FakeSender(), "w1", at(hours=48))
    assert (await get_occurrence_row(db, occ)).state == "OPEN"


async def test_event_reminders_use_got_it(db, make_user):
    user_id, _ = await make_user()
    await make_nudge(db, user_id, "dentist", due=DUE, kind="event")
    sender = FakeSender()
    await delivery.run_once(sender, "w1", NOW)
    assert [b["title"] for b in sender.calls[0][3]] == ["Got it", "Snooze", "Ask Wi"]
    assert sender.calls[0][2].startswith("📅 Heads up: dentist")


async def test_nothing_before_it_is_due(db, make_user):
    user_id, _ = await make_user()
    await make_nudge(db, user_id, due=at(minutes=5))
    sender = FakeSender()
    assert (await delivery.run_once(sender, "w1", NOW)).claimed == 0 and sender.calls == []


async def test_two_workers_never_send_the_same_occurrence(db, make_user):
    user_id, _ = await make_user()
    for index in range(10):
        await make_nudge(db, user_id, f"item {index}", due=at(minutes=-index - 1))
    sender = FakeSender(delay=0.05)
    results = await asyncio.gather(*[delivery.run_once(sender, f"w{i}", NOW) for i in range(4)])
    assert sum(r.sent for r in results) == 10 and len(sender.calls) == 10
    assert len({call[2] for call in sender.calls}) == 10


async def test_a_hundred_due_reminders_all_go_out_in_batches(db, make_user):
    user_id, _ = await make_user()
    for index in range(100):
        await make_nudge(db, user_id, f"r{index}", due=NOW - timedelta(seconds=index + 1))
    sender = FakeSender()
    total = 0
    for _ in range(6):
        total += (await delivery.run_once(sender, "w1", NOW)).sent
    assert total == 100 and len(sender.calls) == 100


# ------------------------------------------------------------ crash recovery

async def test_a_crash_between_claim_and_send_is_requeued_and_sent_exactly_once(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=DUE)
    ids = await delivery.claim(NOW, "crashing-worker")               # claimed, then the worker dies
    assert ids == [occ] and (await get_occurrence_row(db, occ)).claimed_by == "crashing-worker"
    sender = FakeSender()
    assert (await delivery.run_once(sender, "w2", NOW + timedelta(seconds=30))).claimed == 0   # lease still held
    stats = await delivery.run_once(sender, "w2", NOW + timedelta(seconds=get_config().lease_seconds + 5))
    assert stats.reaped == 1 and stats.sent == 1 and len(sender.calls) == 1
    assert (await get_occurrence_row(db, occ)).state == "OPEN"


async def test_a_crash_after_the_send_started_is_never_resent(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=DUE)
    await delivery.claim(NOW, "crashing-worker")
    async with db.session() as session:                                # attempt committed as SENDING, then the crash
        attempt = repo.new_attempt(session, occ, 1, "session", None)
        attempt.state = "SENDING"
    sender = FakeSender()
    later = NOW + timedelta(seconds=get_config().lease_seconds + 5)
    stats = await delivery.run_once(sender, "w2", later)
    row = await get_occurrence_row(db, occ)
    assert stats.reaped == 1 and sender.calls == []
    assert (row.state, row.not_delivered, row.not_delivered_reason) == ("OPEN", True, "unknown")
    [attempt] = await attempts(db, occ)
    assert attempt.state == "UNKNOWN"
    await delivery.run_once(sender, "w2", later + timedelta(hours=1))
    assert sender.calls == []


# -------------------------------------------------------- outcomes / retries

async def test_an_unknown_send_result_is_quarantined_and_not_resent(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=DUE)
    sender = FakeSender([Unknown("ReadTimeout")])
    await delivery.run_once(sender, "w1", NOW)
    await delivery.run_once(sender, "w1", at(hours=2))
    row = await get_occurrence_row(db, occ)
    assert len(sender.calls) == 1 and (row.state, row.not_delivered, row.not_delivered_reason) == ("OPEN", True, "unknown")


async def test_a_retryable_rejection_backs_off_then_succeeds(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=DUE)
    sender = FakeSender([Rejected(500, "1", "boom", True)])
    stats = await delivery.run_once(sender, "w1", NOW)
    row = await get_occurrence_row(db, occ)
    assert stats.retried == 1 and row.state == "SCHEDULED" and row.not_delivered is False
    assert row.next_fire_at == NOW + timedelta(seconds=60)
    await delivery.run_once(sender, "w1", NOW + timedelta(seconds=30))
    assert len(sender.calls) == 1                                            # not yet
    await delivery.run_once(sender, "w1", NOW + timedelta(seconds=61))
    assert len(sender.calls) == 2 and (await get_occurrence_row(db, occ)).state == "OPEN"


async def test_retries_are_exhausted_then_the_reminder_is_flagged_not_delivered(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=DUE)
    sender = FakeSender([Rejected(500, "1", "boom", True)] * 10)
    clock = NOW
    for _ in range(6):
        await delivery.run_once(sender, "w1", clock)
        clock += timedelta(hours=1)
    row = await get_occurrence_row(db, occ)
    assert len(sender.calls) == 4                                            # first try + 3 backoffs
    assert (row.state, row.not_delivered, row.not_delivered_reason) == ("OPEN", True, "rejected:1")


async def test_a_permanent_rejection_is_not_retried_and_stays_open(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=DUE)
    sender = FakeSender([Rejected(400, "131026", "undeliverable", False)])
    await delivery.run_once(sender, "w1", NOW)
    await delivery.run_once(sender, "w1", at(hours=3))
    row = await get_occurrence_row(db, occ)
    assert len(sender.calls) == 1 and (row.state, row.not_delivered, row.not_delivered_reason) == ("OPEN", True, "rejected:131026")


async def test_a_failed_delivery_is_disclosed_once_on_the_next_message(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom", due=DUE)
    await delivery.run_once(FakeSender([Rejected(400, "131026", "x", False)]), "w1", NOW)
    [item] = await service.pending_disclosures(user_id, NOW)
    assert "tried to remind you about \"call Mom\"" in item.text and "still open" in item.text
    await service.mark_disclosed([item.occurrence_id], NOW)
    assert await service.pending_disclosures(user_id, NOW) == []


# ------------------------------------------------------------------- windows

async def test_outside_the_24h_window_a_template_is_used(db, make_user, monkeypatch):
    monkeypatch.setattr(get_config(), "templates_approved", True)
    user_id, _ = await make_user(window_open=False)
    await make_nudge(db, user_id, "call Mom", due=DUE)
    sender = FakeSender()
    await delivery.run_once(sender, "w1", NOW)
    kind, _to, name, params, button_payloads = sender.calls[0]
    assert kind == "template" and name == "wi_nudge_todo_v1" and params == ["call Mom"]
    assert [payloads.decode(p).action for p in button_payloads] == ["done", "snz", "ask"]


async def test_the_event_template_is_used_for_events(db, make_user, monkeypatch):
    monkeypatch.setattr(get_config(), "templates_approved", True)
    user_id, _ = await make_user(window_open=False)
    await make_nudge(db, user_id, "dentist", due=DUE, kind="event")
    sender = FakeSender()
    await delivery.run_once(sender, "w1", NOW)
    assert sender.calls[0][2] == "wi_nudge_event_v1"
    assert [payloads.decode(p).action for p in sender.calls[0][4]] == ["ack", "snz", "ask"]


async def test_an_expired_window_with_no_approved_template_is_not_delivered(db, make_user):
    user_id, _ = await make_user(window_open=False)
    _, occ = await make_nudge(db, user_id, due=DUE)
    sender = FakeSender()
    await delivery.run_once(sender, "w1", NOW)
    row = await get_occurrence_row(db, occ)
    assert sender.calls == [] and (row.state, row.not_delivered_reason) == ("OPEN", "template_unavailable")


async def test_the_window_edge_uses_a_safety_margin(db, make_user, monkeypatch):
    monkeypatch.setattr(get_config(), "templates_approved", True)
    user_id, _ = await make_user(window_open=False)
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = NOW - timedelta(hours=23, minutes=58)
    await make_nudge(db, user_id, due=DUE)
    sender = FakeSender()
    await delivery.run_once(sender, "w1", NOW)
    assert sender.calls[0][0] == "template"                                  # 2 minutes left < 5 minute margin


async def test_a_window_rejection_falls_back_to_a_template(db, make_user, monkeypatch):
    monkeypatch.setattr(get_config(), "templates_approved", True)
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom", due=DUE)
    sender = FakeSender([Rejected(400, "131047", "re-engagement", False)])
    await delivery.run_once(sender, "w1", NOW)
    assert (await get_occurrence_row(db, occ)).state == "SCHEDULED"          # not flagged: switching channel
    await delivery.run_once(sender, "w1", NOW)
    assert [c[0] for c in sender.calls] == ["session", "template"]
    assert (await get_occurrence_row(db, occ)).state == "OPEN"


async def test_touching_inbound_opens_the_window(db, make_user):
    user_id, _ = await make_user(window_open=False)
    await service.touch_inbound(user_id, NOW)
    async with db.session() as session:
        assert (await session.get(NudgePreference, user_id)).last_inbound_at == NOW


# ----------------------------------------------------------- privacy / late

async def test_private_mode_never_puts_the_text_in_a_send(db, make_user, monkeypatch):
    monkeypatch.setattr(get_config(), "templates_approved", True)
    secret = "pay the oncologist"
    in_window, _ = await make_user(privacy="private")
    out_window, _ = await make_user(privacy="private", window_open=False)
    await make_nudge(db, in_window, secret, due=DUE)
    await make_nudge(db, out_window, secret, due=DUE)
    sender = FakeSender()
    await delivery.run_once(sender, "w1", NOW)
    assert len(sender.calls) == 2 and secret not in repr(sender.calls)


async def test_a_reminder_that_is_long_overdue_is_labelled_with_its_original_time(db, make_user):
    user_id, _ = await make_user()
    await make_nudge(db, user_id, "call Mom", due=at(hours=-5))
    sender = FakeSender()
    await delivery.run_once(sender, "w1", NOW)
    assert "(was due today at 10:00 AM)" in sender.calls[0][2]


# ------------------------------------------------------------- pause / opt-out

async def test_a_paused_delivery_sends_and_drops_nothing_then_resumes(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=DUE)
    async with db.session() as session:
        await repo.set_runtime_flag(session, "delivery_paused", True)
    sender = FakeSender()
    stats = await delivery.run_once(sender, "w1", NOW)
    assert stats.paused and sender.calls == [] and (await get_occurrence_row(db, occ)).state == "SCHEDULED"
    async with db.session() as session:
        await repo.set_runtime_flag(session, "delivery_paused", False)
    await delivery.run_once(sender, "w1", NOW)
    assert len(sender.calls) == 1


async def test_the_env_level_delivery_switch_also_pauses(db, make_user, monkeypatch):
    from wi_common.config import get_settings

    user_id, _ = await make_user()
    await make_nudge(db, user_id, due=DUE)
    monkeypatch.setattr(get_settings().feature_flags, "nudges_delivery_enabled", False)
    sender = FakeSender()
    assert (await delivery.run_once(sender, "w1", NOW)).paused and sender.calls == []


async def test_the_creation_flag_does_not_stop_delivery_of_existing_reminders(db, make_user, monkeypatch):
    from wi_common.config import get_settings

    user_id, _ = await make_user()
    await make_nudge(db, user_id, due=DUE)
    monkeypatch.setattr(get_settings().feature_flags, "nudges_enabled", False)
    sender = FakeSender()
    await delivery.run_once(sender, "w1", NOW)
    assert len(sender.calls) == 1


async def test_global_opt_out_blocks_every_proactive_send(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=DUE)
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).opted_out_at = NOW
    sender = FakeSender()
    await delivery.run_once(sender, "w1", NOW)
    row = await get_occurrence_row(db, occ)
    assert sender.calls == [] and row.state == "OPEN" and row.not_delivered is False     # stays visible, silently


async def test_sends_by_default_without_an_explicit_opt_in(db, make_user):
    user_id, _ = await make_user(opted_in=False)
    await make_nudge(db, user_id, due=DUE)
    sender = FakeSender()
    await delivery.run_once(sender, "w1", NOW)
    assert len(sender.calls) == 1


async def test_no_send_without_opt_in(db, make_user, explicit_opt_in):
    user_id, _ = await make_user(opted_in=False)
    await make_nudge(db, user_id, due=DUE)
    sender = FakeSender()
    await delivery.run_once(sender, "w1", NOW)
    assert sender.calls == []


# -------------------------------------------------------------- recurring

async def test_firing_a_recurring_reminder_queues_the_next_and_marks_the_earlier_one_missed(db, make_user):
    user_id, _ = await make_user()
    weekly = {"freq": "weekly", "interval": 1, "byday": [3]}                 # Thursday
    _, first = await make_nudge(db, user_id, "weekly report", due=at(hours=-24 * 7 - 1), recurrence=weekly)
    # The first occurrence fires a week ago and nobody answers...
    sender = FakeSender()
    await delivery.run_once(sender, "w1", at(hours=-24 * 7))
    rows = await occurrences(db, user_id)
    assert [o.state for o, _ in rows] == ["OPEN", "SCHEDULED"] and rows[1][0].due_at == rows[0][0].due_at + timedelta(days=7)
    # ...then the next one fires: the earlier open occurrence becomes MISSED.
    await delivery.run_once(sender, "w1", rows[1][0].due_at + timedelta(minutes=1))
    states = [o.state for o, _ in await occurrences(db, user_id)]
    assert states == ["MISSED", "OPEN", "SCHEDULED"]


async def test_a_series_missing_its_next_occurrence_is_repaired(db, make_user):
    user_id, _ = await make_user()
    weekly = {"freq": "weekly", "interval": 1, "byday": [4]}
    _, occ = await make_nudge(db, user_id, "x", due=at(hours=-2), recurrence=weekly)
    await set_occurrence(db, occ, state="OPEN", next_fire_at=None, fire_count=1)
    async with db.session() as session:
        nudge_ids = [n.id for n in await repo.nudges_without_future_occurrence(session)]
    assert nudge_ids == []                                                    # the OPEN one still counts as live
    await set_occurrence(db, occ, state="DONE")
    assert await delivery.repair_series(NOW) == 1
    assert [o.state for o, _ in await occurrences(db, user_id)] == ["DONE", "SCHEDULED"]


async def test_a_series_ends_after_its_end_date(db, make_user):
    user_id, _ = await make_user()
    daily = {"freq": "daily", "interval": 1}
    nudge_id, occ = await make_nudge(db, user_id, "x", due=DUE, recurrence=daily, ends_on=datetime(2026, 10, 29).date())
    await delivery.run_once(FakeSender(), "w1", NOW)
    rows = await occurrences(db, user_id)
    assert len(rows) == 1                                                     # nothing after the end date
    await set_occurrence(db, occ, state="DONE")
    await delivery.repair_series(NOW)
    from wi_common.db.models import Nudge
    async with db.session() as session:
        assert (await session.get(Nudge, nudge_id)).state == "ENDED"


# ------------------------------------------------------------ status webhooks

async def _sent_attempt(db, make_user, due=DUE):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=due)
    await delivery.run_once(FakeSender(), "w1", NOW)
    return user_id, occ, "wamid.1"


async def test_statuses_never_move_an_attempt_backward(db, make_user):
    _, occ, wamid = await _sent_attempt(db, make_user)
    t = NOW
    assert await service.apply_status(wamid, "read", t)
    await service.apply_status(wamid, "delivered", t)                         # late, out of order
    await service.apply_status(wamid, "sent", t)
    await service.apply_status(wamid, "read", t)                              # duplicate
    [attempt] = await attempts(db, occ)
    assert attempt.wa_status == "read"


async def test_delivered_then_a_stale_failed_is_ignored(db, make_user):
    _, occ, wamid = await _sent_attempt(db, make_user)
    await service.apply_status(wamid, "delivered", NOW)
    await service.apply_status(wamid, "failed", NOW, "131026", "undeliverable")
    row = await get_occurrence_row(db, occ)
    assert (await attempts(db, occ))[0].wa_status == "delivered" and row.not_delivered is False


async def test_a_failed_status_flags_the_reminder_for_disclosure(db, make_user):
    user_id, occ, wamid = await _sent_attempt(db, make_user)
    await service.apply_status(wamid, "sent", NOW)
    await service.apply_status(wamid, "failed", NOW, "131026", "undeliverable")
    row = await get_occurrence_row(db, occ)
    assert (row.state, row.not_delivered, row.not_delivered_reason) == ("OPEN", True, "meta_failed:131026")
    assert len(await service.pending_disclosures(user_id, NOW)) == 1


async def test_a_status_for_an_unknown_message_is_ignored(db):
    assert await service.apply_status("wamid.NOPE", "delivered", NOW) is False


# ------------------------------------------------------------------- metrics

async def test_metrics_report_counts_lag_and_backlog(db, make_user):
    from wi_nudges import metrics

    user_id, _ = await make_user()
    await make_nudge(db, user_id, "on time", due=NOW - timedelta(seconds=10))
    await make_nudge(db, user_id, "late", due=NOW - timedelta(seconds=100))
    await make_nudge(db, user_id, "future", due=at(hours=5))
    async with db.session() as session:
        before = await metrics.collect(session, NOW - timedelta(hours=1), NOW)
    assert before["overdue_unsent"] == 1                                       # only the 100s-late one is past the 60s grace
    sender = FakeSender()
    await delivery.run_once(sender, "w1", NOW)
    async with db.session() as session:
        report = await metrics.collect(session, NOW - timedelta(hours=1), NOW)
    assert report["delivery_attempts"] == {"session/SENT": 2}
    assert report["occurrences_by_state"] == {"OPEN": 2, "SCHEDULED": 1}
    assert report["overdue_unsent"] == 0 and report["events"]["fired"] == 2
    assert 9 <= report["fire_lag_seconds"]["p50"] <= 101 and report["fire_lag_seconds"]["p95"] >= report["fire_lag_seconds"]["p50"]


async def test_the_worker_warns_when_it_is_running_late(db, make_user, caplog):
    import logging

    user_id, _ = await make_user()
    await make_nudge(db, user_id, "very late", due=at(minutes=-30))
    with caplog.at_level(logging.WARNING, logger="wi_nudges.delivery"):
        stats = await delivery.run_once(FakeSender(), "w1", NOW)
    assert stats.max_lag_seconds >= 1700 and "running late" in caplog.text


# ------------------------------------------------------ throughput (finding 2)

async def test_sends_in_a_batch_run_concurrently_not_one_after_another(db, make_user, monkeypatch):
    import time

    monkeypatch.setattr(get_config(), "claim_batch_size", 40)
    user_id, _ = await make_user()
    for index in range(40):
        await make_nudge(db, user_id, f"r{index}", due=NOW - timedelta(seconds=index + 1))
    sender = FakeSender(delay=0.2)                       # sequential would take 40 x 0.2 = 8s
    started = time.monotonic()
    stats = await delivery.run_once(sender, "w1", NOW)
    elapsed = time.monotonic() - started
    assert stats.sent == 40 and len(sender.calls) == 40
    assert 1 < sender.max_in_flight <= get_config().send_concurrency
    assert elapsed < 4, f"40 sends at 0.2s took {elapsed:.1f}s - they are not running concurrently"


async def test_a_backlog_of_a_hundred_drains_fast_at_realistic_latency(db, make_user, monkeypatch):
    """The worker loop end to end, with a real clock: 100 reminders due at
    once, every send taking 0.25s. Sequential sends plus a poll-interval
    sleep after every full batch would take minutes; this must finish in
    seconds and keep fire lag far under the 60s target."""
    import time

    from wi_nudges import worker

    monkeypatch.setattr(get_config(), "poll_interval_seconds", 30.0)       # a sleep between batches would show
    user_id, _ = await make_user()
    real_now = datetime.now(UTC)
    for index in range(100):
        await make_nudge(db, user_id, f"r{index}", due=real_now - timedelta(seconds=1 + index * 0.01))
    # make_user's window is NOW (2026), long past in real time - open it for the real clock.
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = real_now

    sender = FakeSender(delay=0.25)
    stop = asyncio.Event()
    started = time.monotonic()
    task = asyncio.create_task(worker.run_forever(sender, stop, "w1"))
    try:
        deadline = started + 30
        while time.monotonic() < deadline:
            if len(sender.calls) >= 100 and all(o.state == "OPEN" for o, _ in await occurrences(db, user_id)):
                break
            await asyncio.sleep(0.1)
    finally:
        stop.set()
        await asyncio.wait_for(task, timeout=10)
    elapsed = time.monotonic() - started
    rows = await occurrences(db, user_id)
    lags = sorted((o.fired_at - o.due_at).total_seconds() for o, _ in rows)
    p95 = lags[int(len(lags) * 0.95) - 1]
    assert len(rows) == 100 and all(o.state == "OPEN" for o, _ in rows) and len(sender.calls) == 100
    assert elapsed < 15, f"draining 100 reminders took {elapsed:.1f}s"
    assert p95 < 15, f"p95 fire lag was {p95:.1f}s"


async def test_the_worker_loop_does_not_sleep_after_a_full_batch(monkeypatch):
    import time

    from wi_nudges import worker

    cfg = get_config()
    monkeypatch.setattr(cfg, "poll_interval_seconds", 60.0)
    stop = asyncio.Event()
    passes = []

    async def fake_run_once(sender, worker_id, now=None):
        passes.append(time.monotonic())
        if len(passes) >= 4:
            stop.set()
        return delivery.RunStats(claimed=cfg.claim_batch_size if len(passes) < 4 else 3)

    async def noop(*args, **kwargs):
        return 0

    monkeypatch.setattr(delivery, "run_once", fake_run_once)
    monkeypatch.setattr(delivery, "apply_pending_status_events", noop)
    monkeypatch.setattr(delivery, "repair_series", noop)
    started = time.monotonic()
    await asyncio.wait_for(worker.run_forever(object(), stop, "w1"), timeout=5)
    assert len(passes) == 4 and time.monotonic() - started < 2          # three full batches back to back


async def test_an_idle_worker_still_sleeps_between_passes(monkeypatch):
    import time

    from wi_nudges import worker

    cfg = get_config()
    monkeypatch.setattr(cfg, "poll_interval_seconds", 0.3)
    stop = asyncio.Event()
    passes = []

    async def fake_run_once(sender, worker_id, now=None):
        passes.append(time.monotonic())
        return delivery.RunStats(claimed=0)

    async def noop(*args, **kwargs):
        return 0

    monkeypatch.setattr(delivery, "run_once", fake_run_once)
    monkeypatch.setattr(delivery, "apply_pending_status_events", noop)
    monkeypatch.setattr(delivery, "repair_series", noop)
    task = asyncio.create_task(worker.run_forever(object(), stop, "w1"))
    await asyncio.sleep(1.0)
    stop.set()
    await asyncio.wait_for(task, timeout=5)
    assert 2 <= len(passes) <= 5                                         # ~every 0.3s, not a hot loop


async def test_timestamps_are_read_when_written_not_at_the_start_of_the_pass(db, make_user):
    user_id, _ = await make_user()
    real_now = datetime.now(UTC)
    _, occ = await make_nudge(db, user_id, "slow send", due=real_now - timedelta(seconds=1))
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = real_now
    sender = FakeSender(delay=0.4)
    await delivery.run_once(sender, "w1")                                # no pinned clock
    row = await get_occurrence_row(db, occ)
    assert row.fired_at >= real_now + timedelta(seconds=0.35)            # after the 0.4s send, not the pass start


# ---------------------------------------- recording a send outcome (finding: false "unknown")

async def test_a_database_blip_while_recording_does_not_turn_a_delivered_reminder_into_unknown(
        db, make_user, monkeypatch):
    monkeypatch.setattr(delivery, "_RECORD_RETRY_DELAYS", (0, 0))
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom", due=DUE)
    real_record, failures = delivery._record, {"left": 2}

    async def flaky(*args, **kwargs):
        if failures["left"]:
            failures["left"] -= 1
            raise ConnectionError("connection reset")
        return await real_record(*args, **kwargs)

    monkeypatch.setattr(delivery, "_record", flaky)
    sender = FakeSender()
    stats = await delivery.run_once(sender, "w1", NOW)
    row = await get_occurrence_row(db, occ)
    assert (row.state, row.not_delivered, row.claimed_by) == ("OPEN", False, None)
    assert len(sender.calls) == 1 and stats.sent == 1                    # recorded once, counted once
    [attempt] = await attempts(db, occ)
    assert (attempt.state, attempt.wamid) == ("SENT", "wamid.1")


async def test_if_recording_keeps_failing_the_wamid_is_logged_and_the_reaper_flags_unknown(
        db, make_user, monkeypatch, caplog):
    import logging

    monkeypatch.setattr(delivery, "_RECORD_RETRY_DELAYS", (0, 0))
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom", due=DUE)

    async def always_fails(*args, **kwargs):
        raise ConnectionError("db is down")

    monkeypatch.setattr(delivery, "_record", always_fails)
    sender = FakeSender()
    with caplog.at_level(logging.ERROR, logger="wi_nudges.delivery"):
        await delivery.run_once(sender, "w1", NOW)
    record = next(r for r in caplog.records if "could not be recorded" in r.getMessage())
    assert record.wamid == "wamid.1"                                     # so a person can reconcile it
    monkeypatch.undo()                                                    # the database is back
    later = NOW + timedelta(seconds=get_config().lease_seconds + 5)
    await delivery.run_once(FakeSender(), "w2", later)
    row = await get_occurrence_row(db, occ)
    assert (row.state, row.not_delivered, row.not_delivered_reason) == ("OPEN", True, "unknown")
    assert len(sender.calls) == 1                                        # and it was never sent a second time


# ------------------------------------ durable failed-status events (finding 1)

async def _events(db):
    from wi_common.db.models import NudgeStatusEvent

    async with db.session() as session:
        return list((await session.execute(select(NudgeStatusEvent))).scalars().all())


async def test_a_failed_status_that_beats_the_worker_commit_is_applied_by_the_sweep(db, make_user):
    # Meta's `failed` webhook arrives BEFORE the worker has recorded the wamid.
    assert await service.record_status("wamid.EARLY", "failed", NOW, "131026", "undeliverable") is False
    [event] = await _events(db)
    assert event.applied_at is None                                      # stored, not lost

    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom", due=DUE)
    await delivery.run_once(FakeSender([Sent("wamid.EARLY")]), "w1", NOW)      # the attempt now exists
    assert (await get_occurrence_row(db, occ)).not_delivered is False

    assert await delivery.apply_pending_status_events(NOW) == 1
    row = await get_occurrence_row(db, occ)
    assert (row.not_delivered, row.not_delivered_reason) == (True, "meta_failed:131026")
    assert len(await service.pending_disclosures(user_id, NOW)) == 1
    assert (await _events(db))[0].applied_at is not None
    assert await delivery.apply_pending_status_events(NOW) == 0          # idempotent


async def test_a_failed_status_for_a_known_message_applies_at_once_and_is_marked_applied(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=DUE)
    await delivery.run_once(FakeSender(), "w1", NOW)
    assert await service.record_status("wamid.1", "failed", NOW, "131026", "x") is True
    assert (await get_occurrence_row(db, occ)).not_delivered is True
    assert [e.applied_at is not None for e in await _events(db)] == [True]


async def test_a_database_error_while_applying_leaves_the_event_for_the_sweep(db, make_user, monkeypatch):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=DUE)
    await delivery.run_once(FakeSender(), "w1", NOW)
    real_apply = delivery.apply_status

    async def boom(*args, **kwargs):
        raise ConnectionError("db blip")

    monkeypatch.setattr(delivery, "apply_status", boom)
    with pytest.raises(ConnectionError):
        await service.record_status("wamid.1", "failed", NOW, "131026", "x")
    assert [e.applied_at for e in await _events(db)] == [None]            # stored first
    assert (await get_occurrence_row(db, occ)).not_delivered is False
    monkeypatch.setattr(delivery, "apply_status", real_apply)
    assert await delivery.apply_pending_status_events(NOW) == 1
    assert (await get_occurrence_row(db, occ)).not_delivered is True


async def test_a_redelivered_failed_status_is_stored_once(db, make_user):
    for _ in range(3):
        await service.record_status("wamid.DUP", "failed", NOW, "131026", "x")
    assert len(await _events(db)) == 1


async def test_cosmetic_statuses_are_applied_but_never_stored(db, make_user):
    user_id, _ = await make_user()
    _, occ = await make_nudge(db, user_id, due=DUE)
    await delivery.run_once(FakeSender(), "w1", NOW)
    for status in ("sent", "delivered", "read"):
        await service.record_status("wamid.1", status, NOW)
    assert await _events(db) == [] and (await attempts(db, occ))[0].wa_status == "read"


async def test_events_for_messages_that_are_not_reminders_are_pruned_after_three_days(db):
    await service.record_status("wamid.CHAT", "failed", NOW, "131026", "x")
    async with db.session() as session:      # received_at defaults to the real clock; the test runs on NOW
        await session.execute(update(NudgeStatusEvent).values(received_at=NOW))
    assert await delivery.apply_pending_status_events(NOW + timedelta(days=1)) == 0
    assert len(await _events(db)) == 1
    await delivery.apply_pending_status_events(NOW + timedelta(days=4))
    assert await _events(db) == []
