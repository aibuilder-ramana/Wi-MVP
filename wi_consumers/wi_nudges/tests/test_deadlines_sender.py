"""Asking the question: crash safety, the window, guardrails, retries and
what Meta tells us afterwards."""
import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from wi_common.config import get_settings
from wi_common.db.models import ConnectorSyncState, NudgePreference, NudgeRuntimeFlag, PendingAgentAction
from wi_meta import Rejected, Sent, Unknown
from wi_nudges import delivery, payloads
from wi_nudges.config import get_config
from wi_nudges.deadlines import intake, sender as dl

from .conftest import FakeSender
from .deadline_helpers import FakeLlm, add_email, bill, deadline_json, email_text, only_row, rows, update_row
from .helpers import NOW

pytestmark = pytest.mark.asyncio


@pytest.fixture
def send_window(monkeypatch):
    """The configurable send window, switched on (the default is all day: a question goes out as soon as the email is read)."""
    from wi_nudges.config import get_config

    cfg = get_config()
    monkeypatch.setattr(cfg, "deadline_send_start_hour", 8)
    monkeypatch.setattr(cfg, "deadline_send_end_hour", 21)
    monkeypatch.setattr(cfg, "deadline_unconfirmed_tz_start_hour", 10)
    monkeypatch.setattr(cfg, "deadline_unconfirmed_tz_end_hour", 18)
QUESTION = (
    "An email from Acme Electric says you have a payment of $84.20 due Saturday, November 14. Want a reminder on Friday, November 13 at 9:00 AM? "
    "Reply YES or NO."
)


@pytest.fixture
def live(monkeypatch):
    """Deadlines on for everyone listed, sending on."""
    def turn_on(*phones, send=True):
        flags = get_settings().feature_flags
        monkeypatch.setattr(flags, "nudges_deadlines_enabled", True)
        monkeypatch.setattr(flags, "nudges_allowlist", ",".join(phones))
        monkeypatch.setattr(flags, "nudges_deadlines_send_enabled", send)
    return turn_on


async def pending_row(db, user_id, thread="t1", amount=None, account=None, **email):
    """A real stored PENDING suggestion, made by the intake path. `amount`/`account`
    make a different bill (the email really contains them, as grounding requires)."""
    if amount or account:
        content, answer = bill(amount=amount or "$84.20", account=account)
        email.setdefault("content", content)
    else:
        answer = None
    event = await add_email(db, user_id, thread_id=thread, **email)
    assert await intake.handle(event, event.content, FakeLlm(answer) if answer else FakeLlm(), "m", NOW) == "stored"
    return [r for r in await rows(db, user_id) if r.source_id == event.source_id][0]


async def pending_actions(db):
    async with db.session() as session:
        return list((await session.execute(select(PendingAgentAction))).scalars().all())


async def run(sender, now=NOW, worker="w1"):
    return await dl.run_once(sender, worker, now)


# ------------------------------------------------------------------ sending

async def test_in_shadow_mode_nothing_is_sent(db, make_user, live):
    user_id, phone = await make_user()
    live(phone, send=False)
    await pending_row(db, user_id)
    sender = FakeSender()
    await run(sender)
    assert sender.calls == [] and (await only_row(db)).status == "PENDING" and await pending_actions(db) == []


async def test_a_queued_backfill_suggestion_is_suppressed_before_send(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    async with db.session() as session:
        stream = (await session.execute(select(ConnectorSyncState))).scalar_one()
        stream.extra = {**(stream.extra or {}), "nudges_discovery_started_at": NOW.isoformat()}

    sender = FakeSender()
    await run(sender)

    row = await only_row(db)
    assert sender.calls == []
    assert (row.status, row.suppressed_reason) == ("SUPPRESSED", "before_discovery")
    assert await pending_actions(db) == []


async def test_a_pending_suggestion_is_asked_once_as_plain_text(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    sender = FakeSender()
    stats = await run(sender)
    assert (stats.considered, stats.sent) == (1, 1)
    [(kind, to, body)] = sender.calls
    assert (kind, to, body) == ("text", phone.lstrip("+"), QUESTION)
    row = await only_row(db)
    assert (row.status, row.delivery_state, row.wamid, row.attempt_count) == ("OPEN", "SENT", "wamid.1", 1)
    assert (row.claimed_by, row.lease_until, row.last_error_code) == (None, None, None)
    assert row.sent_at == NOW and row.last_attempt_at == NOW and row.expires_at == NOW + timedelta(hours=24)


async def test_the_question_names_the_sender_and_amount_but_never_the_account(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    sender = FakeSender()
    await run(sender)
    body = sender.calls[0][2]
    assert "Acme Electric" in body and "$84.20" in body
    assert "ending" not in body and "It says" not in body


async def test_the_pending_action_exists_with_the_same_expiry_as_the_suggestion(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    await run(FakeSender())
    row = await only_row(db)
    [pending] = await pending_actions(db)
    assert (pending.id, pending.kind, pending.status.value) == (row.pending_action_id, "nudge_deadline_suggestion", "PENDING")
    assert pending.expires_at == row.expires_at == NOW + timedelta(hours=24)
    assert pending.payload["suggestion_id"] == str(row.id) and pending.payload["question"] == QUESTION


async def test_the_claim_is_committed_before_meta_is_called(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    seen = {}

    def spy(sender_obj, plan):
        # Runs in the send thread, after the claim transaction committed. A fresh
        # connection (not the test's session) proves the rows are visible to others.
        import asyncio as aio
        seen["rows"] = aio.run_coroutine_threadsafe(_snapshot(db), loop).result(5)
        return Sent("wamid.spy")

    loop = asyncio.get_running_loop()
    monkeypatch.setattr(dl, "_send", spy)
    await run(FakeSender())
    status, delivery_state, pending_count = seen["rows"]
    assert (status, delivery_state, pending_count) == ("OPEN", "SENDING", 1)


async def _snapshot(db):
    async with db.session() as session:
        from wi_common.db.models import DeadlineSuggestion
        row = (await session.execute(select(DeadlineSuggestion))).scalar_one()
        count = len((await session.execute(select(PendingAgentAction))).scalars().all())
        return row.status, row.delivery_state, count


async def test_a_crash_after_the_claim_commits_never_resends_and_keeps_a_yes_working(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)

    def crash(sender_obj, plan):
        raise SystemExit("worker killed")

    real_send = dl._send
    monkeypatch.setattr(dl, "_send", crash)
    with pytest.raises(SystemExit):
        await run(FakeSender())
    row = await only_row(db)
    assert (row.status, row.delivery_state) == ("OPEN", "SENDING")                       # claimed, nothing recorded
    [pending] = await pending_actions(db)
    assert pending.status.value == "PENDING"                                             # a "yes" would still resolve

    monkeypatch.setattr(dl, "_send", real_send)
    sender = FakeSender()
    await run(sender, NOW + timedelta(seconds=30))
    assert sender.calls == []                                                            # lease still held
    stats = await run(sender, NOW + timedelta(seconds=get_config().deadline_lease_seconds + 5))
    assert sender.calls == [] and stats.sent == 0
    row = await only_row(db)
    assert (row.status, row.delivery_state, row.last_error_code) == ("OPEN", "UNKNOWN", "lease_expired")
    assert (await pending_actions(db))[0].status.value == "PENDING"


async def test_a_crash_after_meta_accepted_but_before_recording_is_unknown_and_not_resent(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)

    async def lost(*args, **kwargs):
        raise RuntimeError("database went away")

    real_record = dl._record
    monkeypatch.setattr(dl, "_record", lost)
    monkeypatch.setattr(dl, "_RECORD_RETRY_DELAYS", (0.0, 0.0))
    sender = FakeSender()
    await run(sender)
    assert len(sender.calls) == 1                                                        # Meta did get it
    monkeypatch.setattr(dl, "_record", real_record)
    later = NOW + timedelta(seconds=get_config().deadline_lease_seconds + 5)
    await run(sender, later)
    await run(sender, later + timedelta(minutes=10))
    assert len(sender.calls) == 1
    row = await only_row(db)
    assert (row.status, row.delivery_state) == ("OPEN", "UNKNOWN")


async def test_recording_survives_a_brief_database_hiccup(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    real = dl._record
    attempts = {"n": 0}

    async def flaky(*args, **kwargs):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("blip")
        return await real(*args, **kwargs)

    monkeypatch.setattr(dl, "_record", flaky)
    monkeypatch.setattr(dl, "_RECORD_RETRY_DELAYS", (0.0, 0.0))
    await run(FakeSender())
    assert (await only_row(db)).delivery_state == "SENT"


async def test_two_workers_never_ask_the_same_question_twice(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    sender = FakeSender(delay=0.1)
    await asyncio.gather(*[run(sender, worker=f"w{i}") for i in range(4)])
    assert len(sender.calls) == 1 and len(await pending_actions(db)) == 1


async def test_one_open_question_at_a_time_even_with_two_workers(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone)
    monkeypatch.setattr(get_config(), "deadline_daily_cap", 5)                            # isolate the open rule
    await pending_row(db, user_id, thread="t1")
    await pending_row(db, user_id, thread="t2", amount="$61.05")
    sender = FakeSender(delay=0.05)
    await asyncio.gather(run(sender, worker="a"), run(sender, worker="b"))
    assert len(sender.calls) == 1
    statuses = sorted(r.status for r in await rows(db))
    assert statuses == ["OPEN", "PENDING"]


async def test_the_next_question_goes_out_once_the_first_is_answered(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone)
    monkeypatch.setattr(get_config(), "deadline_daily_cap", 5)
    first = await pending_row(db, user_id, thread="t1")
    await pending_row(db, user_id, thread="t2", amount="$61.05")
    sender = FakeSender()
    await run(sender)
    await update_row(db, first.id, status="DECLINED")
    await run(sender)
    assert len(sender.calls) == 2


async def test_an_unanswered_question_blocks_the_next_one_until_it_lapses(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone)
    monkeypatch.setattr(get_config(), "deadline_daily_cap", 5)
    await pending_row(db, user_id, thread="t1")
    await pending_row(db, user_id, thread="t2", amount="$61.05")
    sender = FakeSender()
    await run(sender)
    await run(sender, NOW + timedelta(hours=23))
    assert len(sender.calls) == 1
    day_two = NOW + timedelta(hours=24, minutes=5)
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = day_two - timedelta(minutes=1)
    stats = await run(sender, day_two)                      # first lapses (expired), the second goes out
    assert stats.expired == 1 and len(sender.calls) == 2


async def test_the_daily_cap_is_one_question_per_local_day(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    first = await pending_row(db, user_id, thread="t1")
    await pending_row(db, user_id, thread="t2", amount="$61.05")
    sender = FakeSender()
    await run(sender)
    await update_row(db, first.id, status="DECLINED")        # answered, but the allowance for today is used
    await run(sender, NOW + timedelta(hours=1))
    assert len(sender.calls) == 1
    await run(sender, NOW + timedelta(hours=19))             # next morning, 10 AM Pacific
    assert len(sender.calls) == 2


async def test_an_unknown_outcome_still_uses_up_the_days_allowance(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    first = await pending_row(db, user_id, thread="t1")
    await pending_row(db, user_id, thread="t2", amount="$61.05")
    sender = FakeSender([Unknown("timeout")])
    await run(sender)
    await update_row(db, first.id, status="EXPIRED")
    await run(sender, NOW + timedelta(hours=1))
    assert len(sender.calls) == 1


async def test_questions_for_different_users_do_not_block_each_other(db, make_user, live):
    a, phone_a = await make_user()
    b, phone_b = await make_user()
    live(phone_a, phone_b)
    await pending_row(db, a, thread="ta")
    await pending_row(db, b, thread="tb")
    sender = FakeSender()
    assert (await run(sender)).sent == 2


@pytest.mark.parametrize("hour_utc,sends", [(14, False), (15, True), (23, True), (3, True), (4, False)])
async def test_a_question_is_only_asked_between_eight_and_nine_local(db, make_user, live, hour_utc, sends, send_window):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    when = datetime(2026, 10, 29 if hour_utc >= 12 else 30, hour_utc, 0, tzinfo=timezone.utc)   # PDT is UTC-7: 14:00 UTC is 7 AM, 15:00 is 8 AM, 03:00 is 8 PM, 04:00 is 9 PM
    # keep the window open at the test's clock
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = when
    sender = FakeSender()
    await run(sender, when)
    assert bool(sender.calls) is sends


@pytest.mark.parametrize("hour_utc", [14, 15, 23, 3, 4, 10])
async def test_by_default_a_question_goes_out_at_any_hour(db, make_user, live, hour_utc):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    when = datetime(2026, 10, 29 if hour_utc >= 12 else 30, hour_utc, 0, tzinfo=timezone.utc)
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = when
    sender = FakeSender()
    await run(sender, when)
    assert sender.calls, f"nothing was sent at {hour_utc}:00 UTC"


# -------------------------------------------------------- recomputed at send time

async def test_the_reminder_time_is_recomputed_when_the_question_is_sent(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    body = "Your payment of $84.20 is due by October 30, 2026."
    event = await add_email(db, user_id, content=email_text(body=body), received=NOW - timedelta(hours=8))
    morning = datetime(2026, 10, 29, 14, 0, tzinfo=timezone.utc)                           # 7 AM Pacific, due tomorrow
    answer = deadline_json(due_date="2026-10-30", evidence="Your payment of $84.20 is due by October 30, 2026")
    assert await intake.handle(event, event.content, FakeLlm(answer), "m", morning) == "stored"
    assert (await only_row(db)).remind_at == datetime(2026, 10, 29, 16, 0, tzinfo=timezone.utc)   # today 9 AM
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = NOW
    sender = FakeSender()
    await run(sender, NOW)                                  # 3 PM: the 9 AM slot is gone, so the evening
    assert "this evening at 6:00 PM" in sender.calls[0][2]
    assert (await only_row(db)).remind_at == datetime(2026, 10, 30, 1, 0, tzinfo=timezone.utc)


async def test_a_suggestion_with_no_time_left_is_closed_instead_of_asked(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    body = "Your payment of $84.20 is due by October 30, 2026."
    event = await add_email(db, user_id, content=email_text(body=body), received=NOW - timedelta(hours=8))
    answer = deadline_json(due_date="2026-10-30", evidence="Your payment of $84.20 is due by October 30, 2026")
    await intake.handle(event, event.content, FakeLlm(answer), "m", datetime(2026, 10, 29, 14, 0, tzinfo=timezone.utc))
    late = datetime(2026, 10, 30, 3, 40, tzinfo=timezone.utc)                                # 8:40 PM Pacific: too late
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = late
    sender = FakeSender()
    stats = await run(sender, late)
    assert sender.calls == [] and stats.expired == 1
    row = await only_row(db)
    assert (row.status, row.last_error_code) == ("EXPIRED", "no_time_left")


# ----------------------------------------------------------------- user state

async def test_a_user_who_turns_reminders_off_before_the_question_is_not_asked(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).opted_out_at = NOW
    sender = FakeSender()
    await run(sender)
    assert sender.calls == [] and (await only_row(db)).status == "PENDING"


async def test_removing_the_number_from_the_allowlist_stops_the_question(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    live("+19998887777")
    sender = FakeSender()
    await run(sender)
    assert sender.calls == []


async def test_turning_the_deadlines_flag_off_stops_new_questions_but_not_the_housekeeping(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone)
    asked_row = await pending_row(db, user_id, thread="t1")
    await run(FakeSender())                                             # one question in flight
    waiting = await pending_row(db, user_id, thread="t2", amount="$61.05")
    monkeypatch.setattr(get_settings().feature_flags, "nudges_deadlines_enabled", False)
    sender = FakeSender()
    stats = await run(sender, NOW + timedelta(hours=25))               # the open one lapses; nothing new is asked
    assert sender.calls == [] and stats.expired == 1
    assert (await update_status(db, asked_row.id)) == "EXPIRED" and (await update_status(db, waiting.id)) == "PENDING"


async def update_status(db, suggestion_id):
    from wi_common.db.models import DeadlineSuggestion
    async with db.session() as session:
        return (await session.get(DeadlineSuggestion, suggestion_id)).status


async def test_with_the_plumbing_off_the_pass_does_nothing_at_all(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    monkeypatch.setattr(get_settings().feature_flags, "nudges_plumbing_enabled", False)
    sender = FakeSender()
    stats = await run(sender, NOW + timedelta(days=30))
    assert sender.calls == [] and stats.expired == 0 and (await only_row(db)).status == "PENDING"


async def test_a_delivery_pause_stops_questions_too(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    async with db.session() as session:
        session.add(NudgeRuntimeFlag(key="delivery_paused", bool_value=True))
    sender = FakeSender()
    await run(sender)
    assert sender.calls == []
    async with db.session() as session:
        (await session.get(NudgeRuntimeFlag, "delivery_paused")).bool_value = False
    await run(sender)
    assert len(sender.calls) == 1


# ------------------------------------------------------------------- windows

async def test_outside_the_window_without_a_template_the_question_waits(db, make_user, live):
    user_id, phone = await make_user(window_open=False)
    live(phone)
    await pending_row(db, user_id)
    sender = FakeSender()
    stats = await run(sender)
    assert sender.calls == [] and stats.held == 1
    row = await only_row(db)
    assert (row.status, row.attempt_count, row.delivery_state) == ("PENDING", 0, "NOT_SENT")
    assert await pending_actions(db) == []


async def test_the_question_goes_out_as_soon_as_the_user_next_messages(db, make_user, live):
    user_id, phone = await make_user(window_open=False)
    live(phone)
    await pending_row(db, user_id)
    sender = FakeSender()
    await run(sender)
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = NOW
    await run(sender, NOW + timedelta(seconds=20))
    assert len(sender.calls) == 1 and sender.calls[0][0] == "text"


async def test_a_window_older_than_a_day_counts_as_closed(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = NOW - timedelta(hours=23, minutes=58)
    sender = FakeSender()
    await run(sender)
    assert sender.calls == []


async def test_the_shared_window_rule_is_the_one_reminders_use(db, make_user):
    user_id, _ = await make_user()
    async with db.session() as session:
        prefs = await session.get(NudgePreference, user_id)
        assert delivery.session_window_open(prefs, NOW) and not delivery.session_window_open(prefs, NOW, window_rejected=True)
        assert not delivery.session_window_open(prefs, NOW + timedelta(hours=24))
        prefs.last_inbound_at = None
        assert not delivery.session_window_open(prefs, NOW)
        assert delivery.choose_channel(prefs, NOW, [], "todo") == (None, None)      # Phase 1 behaviour unchanged


async def test_with_an_approved_deadline_template_the_question_goes_out_as_a_template(db, make_user, live, monkeypatch):
    user_id, phone = await make_user(window_open=False)
    live(phone)
    monkeypatch.setattr(get_config(), "deadline_templates_approved", True)
    await pending_row(db, user_id)
    sender = FakeSender()
    await run(sender)
    [(kind, to, name, params, buttons)] = sender.calls
    assert (kind, name) == ("template", "wi_deadline_suggestion_v1")
    assert params == ["a payment due Saturday, November 14", "on Friday, November 13 at 9:00 AM"]
    [pending] = await pending_actions(db)
    decoded = [payloads.decode(b) for b in buttons]
    assert [(d.action, d.id, d.arg) for d in decoded] == [("cf", str(pending.id), a) for a in ("y", "n", "d")]
    assert (await only_row(db)).delivery_state == "SENT"


async def test_the_reminder_templates_approval_switch_does_not_enable_the_deadline_template(db, make_user, live, monkeypatch):
    user_id, phone = await make_user(window_open=False)
    live(phone)
    monkeypatch.setattr(get_config(), "templates_approved", True)               # Phase 1's switch
    await pending_row(db, user_id)
    sender = FakeSender()
    await run(sender)
    assert sender.calls == []


async def test_a_window_closed_rejection_cancels_the_pending_action_and_waits(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    sender = FakeSender([Rejected(400, "131047", "Re-engagement message", False)])
    stats = await run(sender)
    assert stats.retried == 1
    row = await only_row(db)
    assert (row.status, row.delivery_state, row.last_error_code) == ("PENDING", "NOT_SENT", "131047")
    assert (row.pending_action_id, row.expires_at, row.claimed_by) == (None, None, None)
    [pending] = await pending_actions(db)
    assert pending.status.value == "CANCELLED"
    await run(sender, NOW + timedelta(minutes=5))
    assert len(sender.calls) == 1                                               # window still believed closed
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = NOW + timedelta(minutes=10)
    await run(sender, NOW + timedelta(minutes=11))
    assert len(sender.calls) == 2
    row = await only_row(db)
    assert (row.status, row.delivery_state, row.attempt_count) == ("OPEN", "SENT", 2)
    pendings = await pending_actions(db)
    assert sorted(p.status.value for p in pendings) == ["CANCELLED", "PENDING"] and row.pending_action_id in {p.id for p in pendings}


# ------------------------------------------------------------ failures and retries

async def test_a_retryable_rejection_is_retried_after_the_backoff(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    sender = FakeSender([Rejected(503, "http_error", "unavailable", True)])
    await run(sender)
    assert (await only_row(db)).status == "PENDING" and (await pending_actions(db))[0].status.value == "CANCELLED"
    await run(sender, NOW + timedelta(seconds=30))
    assert len(sender.calls) == 1                                               # backoff (60s) not over
    await run(sender, NOW + timedelta(seconds=61))
    assert len(sender.calls) == 2 and (await only_row(db)).delivery_state == "SENT"


async def test_after_the_retries_are_used_up_the_suggestion_fails_and_is_not_asked(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    sender = FakeSender([Rejected(503, "http_error", "down", True)] * 10)
    clock = NOW
    for _ in range(8):
        await run(sender, clock)
        clock += timedelta(minutes=20)
        async with db.session() as session:
            (await session.get(NudgePreference, user_id)).last_inbound_at = clock
    row = await only_row(db)
    assert (row.status, row.delivery_state) == ("FAILED", "FAILED")
    assert len(sender.calls) == len(get_config().deadline_retry_backoff_seconds) + 1
    assert all(p.status.value == "CANCELLED" for p in await pending_actions(db))


async def test_a_permanent_rejection_fails_at_once(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    sender = FakeSender([Rejected(400, "131026", "recipient cannot receive", False)])
    stats = await run(sender)
    row = await only_row(db)
    assert stats.failed == 1 and (row.status, row.delivery_state, row.last_error_code) == ("FAILED", "FAILED", "131026")
    assert (await pending_actions(db))[0].status.value == "CANCELLED"
    await run(sender, NOW + timedelta(hours=1))
    assert len(sender.calls) == 1


async def test_an_unknown_send_outcome_is_kept_open_and_never_resent(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    sender = FakeSender([Unknown("ReadTimeout")])
    stats = await run(sender)
    row = await only_row(db)
    assert stats.unknown == 1 and (row.status, row.delivery_state, row.wamid) == ("OPEN", "UNKNOWN", None)
    assert (await pending_actions(db))[0].status.value == "PENDING"
    await run(sender, NOW + timedelta(minutes=30))
    assert len(sender.calls) == 1


async def test_an_exception_from_the_client_is_treated_as_unknown(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    sender = FakeSender([RuntimeError("socket reset")])
    await run(sender)
    assert (await only_row(db)).delivery_state == "UNKNOWN" and len(sender.calls) == 1


async def test_a_message_our_own_validation_refuses_fails_without_reaching_meta(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    sender = FakeSender([ValueError("body too long")])
    await run(sender)
    row = await only_row(db)
    assert (row.status, row.last_error_code) == ("FAILED", "invalid_message")


# ------------------------------------------------------------------- sweeps

async def test_an_unanswered_question_expires_with_its_pending_action(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    await run(FakeSender())
    stats = await run(FakeSender(), NOW + timedelta(hours=24, minutes=1))
    row = await only_row(db)
    assert stats.expired == 1 and (row.status, row.last_error_code) == ("EXPIRED", "no_reply")
    [pending] = await pending_actions(db)
    assert pending.status.value == "EXPIRED"


async def test_a_waiting_suggestion_whose_deadline_has_passed_is_closed(db, make_user, live):
    user_id, phone = await make_user(window_open=False)
    live(phone)
    await pending_row(db, user_id)
    await run(FakeSender(), datetime(2026, 11, 17, 18, 0, tzinfo=timezone.utc))
    row = await only_row(db)
    assert (row.status, row.last_error_code) == ("EXPIRED", "deadline_passed")


async def test_old_rows_are_purged_by_the_retention_rules(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    keep = await pending_row(db, user_id, thread="keep")
    old = await pending_row(db, user_id, thread="old", amount="$1.00")
    await update_row(db, old.id, due_date=date(2026, 7, 1))
    removed = await dl.purge(NOW)
    assert removed == 1 and [r.id for r in await rows(db)] == [keep.id]


async def accepted_with_reminder(db, make_user, live):
    from wi_nudges import service
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    await run(FakeSender())
    reply = await service.handle_deadline_reply(user_id, phone, "yes", "wamid.in.1", NOW)
    assert reply.nudge_id
    return user_id, phone, await only_row(db)


async def test_an_accepted_suggestion_keeps_its_provenance_while_the_reminder_exists(db, make_user, live):
    user_id, phone, row = await accepted_with_reminder(db, make_user, live)
    long_after = datetime(2027, 3, 1, 12, 0, tzinfo=timezone.utc)                       # well past due date + retention
    assert await dl.purge(long_after) == 1                                              # scrubbed, not deleted
    kept = await only_row(db)
    assert kept.id == row.id and kept.status == "ACCEPTED" and kept.nudge_id == row.nudge_id
    assert (kept.sender_display, kept.sender_domain, kept.email_received_at) == ("Acme Electric", "acme-electric.com", row.email_received_at)
    assert (kept.evidence, kept.amount_text, kept.amount_norm, kept.account_ref, kept.action) == (None, None, None, None, None)
    assert await dl.purge(long_after) == 0                                              # nothing more to scrub


async def test_why_did_you_remind_me_still_works_after_the_quote_is_scrubbed(db, make_user, live):
    from wi_nudges import service
    from wi_nudges.schemas import NudgeCommand, NudgeContext
    user_id, phone, _ = await accepted_with_reminder(db, make_user, live)
    await dl.purge(datetime(2027, 3, 1, 12, 0, tzinfo=timezone.utc))
    reply = await service.handle_command(
        NudgeContext(user_id, phone, "wamid.in.9", NOW),
        NudgeCommand(action="list", request="why did you remind me about that", target_text="Acme"),
    )
    assert "after an email from Acme Electric (received Oct 29) mentioned the deadline" in reply.text


async def test_the_suggestion_is_deleted_once_its_reminder_is_gone(db, make_user, live):
    from wi_common.db.models import Nudge
    user_id, phone, row = await accepted_with_reminder(db, make_user, live)
    async with db.session() as session:
        await session.delete(await session.get(Nudge, row.nudge_id))
    assert await dl.purge(datetime(2027, 3, 1, 12, 0, tzinfo=timezone.utc)) == 1
    assert await rows(db) == []


async def test_an_accepted_suggestion_inside_the_retention_period_is_untouched(db, make_user, live):
    _, _, row = await accepted_with_reminder(db, make_user, live)
    assert await dl.purge(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)) == 0
    assert (await only_row(db)).evidence == row.evidence


# ---------------------------------------------------------- Meta status webhooks

async def asked(db, make_user, live, **kw):
    user_id, phone = await make_user(**kw)
    live(phone)
    await pending_row(db, user_id)
    await run(FakeSender())
    return user_id, await only_row(db)


async def test_a_late_failure_for_an_unanswered_question_cancels_it(db, make_user, live):
    _, row = await asked(db, make_user, live)
    assert await delivery.record_status(row.wamid, "failed", NOW, "131026", "undeliverable") is True
    row = await only_row(db)
    assert (row.status, row.delivery_state, row.last_error_code) == ("FAILED", "FAILED", "131026")
    assert (await pending_actions(db))[0].status.value == "CANCELLED"


async def test_a_late_window_closed_failure_puts_it_back_to_wait(db, make_user, live):
    _, row = await asked(db, make_user, live)
    await delivery.record_status(row.wamid, "failed", NOW, "131047", "re-engagement")
    row = await only_row(db)
    assert (row.status, row.delivery_state) == ("PENDING", "NOT_SENT")


async def test_a_failure_for_a_question_already_answered_changes_nothing(db, make_user, live):
    _, row = await asked(db, make_user, live)
    await update_row(db, row.id, status="ACCEPTED")
    await delivery.record_status(row.wamid, "failed", NOW, "131026", "x")
    assert (await only_row(db)).status == "ACCEPTED"


async def test_delivered_and_read_statuses_are_accepted_and_ignored(db, make_user, live):
    _, row = await asked(db, make_user, live)
    assert await delivery.record_status(row.wamid, "delivered", NOW) is True
    assert await delivery.record_status(row.wamid, "read", NOW) is True
    assert (await only_row(db)).status == "OPEN"


async def test_a_message_id_that_is_neither_a_reminder_nor_a_suggestion_is_not_matched(db, make_user, live):
    await asked(db, make_user, live)
    assert await delivery.record_status("wamid.stranger", "delivered", NOW) is False


async def test_statuses_for_a_question_in_flight_are_still_reconciled_after_the_feature_is_switched_off(db, make_user, live, monkeypatch):
    _, row = await asked(db, make_user, live)
    monkeypatch.setattr(get_settings().feature_flags, "nudges_deadlines_enabled", False)
    assert await delivery.record_status(row.wamid, "failed", NOW, "131026", "x") is True
    assert (await only_row(db)).status == "FAILED"


async def test_a_missing_table_cannot_break_status_handling_for_other_messages(db, make_user, live):
    from sqlalchemy import text as sql
    await asked(db, make_user, live)
    async with db._engine.begin() as conn:
        await conn.execute(sql("DROP TABLE deadline_suggestions"))
    assert await delivery.record_status("wamid.some.other.message", "delivered", NOW) is False
    assert await delivery.record_status("wamid.some.other.message", "failed", NOW, "131026", "x") is False


async def test_a_late_failure_after_delivered_does_not_cancel_the_question(db, make_user, live):
    _, row = await asked(db, make_user, live)
    await delivery.record_status(row.wamid, "delivered", NOW)
    await delivery.record_status(row.wamid, "failed", NOW + timedelta(seconds=5), "131026", "late and out of order")
    row = await only_row(db)
    assert (row.status, row.delivery_state, row.wa_status) == ("OPEN", "SENT", "delivered")
    assert (await pending_actions(db))[0].status.value == "PENDING"


async def test_a_late_failure_after_read_is_ignored_too(db, make_user, live):
    _, row = await asked(db, make_user, live)
    for status in ("sent", "delivered", "read"):
        await delivery.record_status(row.wamid, status, NOW)
    await delivery.record_status(row.wamid, "failed", NOW, "131047", "x")
    assert (await only_row(db)).wa_status == "read" and (await only_row(db)).status == "OPEN"


async def test_statuses_never_move_backwards(db, make_user, live):
    _, row = await asked(db, make_user, live)
    await delivery.record_status(row.wamid, "read", NOW)
    await delivery.record_status(row.wamid, "delivered", NOW)
    await delivery.record_status(row.wamid, "sent", NOW)
    assert (await only_row(db)).wa_status == "read"


async def test_a_delivered_status_settles_a_question_whose_send_outcome_was_unknown(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    await run(FakeSender([Unknown("ReadTimeout")]))
    assert (await only_row(db)).delivery_state == "UNKNOWN"
    # An unknown send has no message id to match; give it one the way a reconciliation would.
    row = await only_row(db)
    await update_row(db, row.id, wamid="wamid.found")
    await delivery.record_status("wamid.found", "delivered", NOW)
    assert (await only_row(db)).delivery_state == "SENT"


async def test_a_failure_that_beats_the_recording_of_the_message_id_is_applied_by_the_sweep(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    assert await delivery.record_status("wamid.early", "failed", NOW, "131026", "x") is False     # stored, not yet matched
    await run(FakeSender([Sent("wamid.early")]))
    assert await delivery.apply_pending_status_events(NOW) == 1
    assert (await only_row(db)).status == "FAILED"


# ------------------------------------------- an answer that arrives while the send is in flight

class AnsweringSender(FakeSender):
    """Sends, and the user's tap lands before the worker records the outcome."""

    def __init__(self, loop, user_id, phone, answer="y", results=None):
        super().__init__(results)
        self.loop, self.user_id, self.phone, self.answer = loop, user_id, phone, answer

    def send_text_checked(self, to_number, body):
        from wi_nudges import service
        result = super().send_text_checked(to_number, body)
        asyncio.run_coroutine_threadsafe(
            service.handle_deadline_reply(self.user_id, self.phone, self.answer, "wamid.in.race", NOW), self.loop,
        ).result(10)
        return result


@pytest.mark.parametrize("outcome", [
    pytest.param(None, id="sent"),
    pytest.param(Unknown("ReadTimeout"), id="unknown"),
    pytest.param(Rejected(400, "131047", "Re-engagement", False), id="window-closed"),
    pytest.param(Rejected(503, "http_error", "down", True), id="retryable"),
    pytest.param(Rejected(400, "131026", "undeliverable", False), id="permanent"),
])
async def test_an_answer_that_beats_the_send_record_is_never_undone_or_left_sending(db, make_user, live, outcome):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    sender = AnsweringSender(asyncio.get_running_loop(), user_id, phone, "y", [outcome] if outcome else None)
    await run(sender)
    row = await only_row(db)
    assert row.status == "ACCEPTED" and row.nudge_id is not None
    assert (row.delivery_state, row.claimed_by, row.lease_until) == ("SENT", None, None)
    await run(FakeSender(), NOW + timedelta(minutes=10))
    row = await only_row(db)
    assert (row.status, row.delivery_state) == ("ACCEPTED", "SENT")


async def test_a_no_that_beats_the_send_record_also_settles_delivery(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    await run(AnsweringSender(asyncio.get_running_loop(), user_id, phone, "no", [Unknown("x")]))
    row = await only_row(db)
    assert (row.status, row.delivery_state) == ("DECLINED", "SENT")


async def test_an_answered_question_whose_send_was_never_recorded_is_settled_by_the_reaper(db, make_user, live, monkeypatch):
    from wi_nudges import service
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)

    def crash(sender_obj, plan):
        raise SystemExit("worker killed")

    real = dl._send
    monkeypatch.setattr(dl, "_send", crash)
    with pytest.raises(SystemExit):
        await run(FakeSender())
    monkeypatch.setattr(dl, "_send", real)
    await update_row(db, (await only_row(db)).id, delivery_state="SENDING")             # claimed, never recorded
    assert (await service.handle_deadline_reply(user_id, phone, "yes", "wamid.in.3", NOW)).text.startswith("Done.")
    row = await only_row(db)
    assert (row.status, row.delivery_state) == ("ACCEPTED", "SENT")                      # the answer settled it
    await update_row(db, row.id, delivery_state="SENDING", claimed_by="dead-worker", lease_until=NOW - timedelta(minutes=5))
    await run(FakeSender(), NOW + timedelta(minutes=1))
    row = await only_row(db)
    assert (row.status, row.delivery_state, row.claimed_by) == ("ACCEPTED", "SENT", None)


async def test_before_the_migration_status_handling_warns_once_a_minute_without_a_traceback(db, make_user, live, caplog):
    from sqlalchemy import text as sql
    import logging

    await asked(db, make_user, live)
    async with db._engine.begin() as conn:
        await conn.execute(sql("DROP TABLE deadline_suggestions"))
    delivery._last_lookup_warning = float("-inf")
    with caplog.at_level(logging.WARNING, logger="wi_nudges.delivery"):
        for index in range(5):
            assert await delivery.record_status(f"wamid.other.{index}", "delivered", NOW) is False
    warnings = [r for r in caplog.records if "has the migration run" in r.message]
    assert len(warnings) == 1 and warnings[0].exc_info is None


# ------------------------------------------------------- holding is explained

async def held_reasons(db, make_user, live, caplog, *, user_kw=None, now=NOW, setup=None):
    import logging
    from wi_nudges.deadlines import sender as sender_module

    user_id, phone = await make_user(**(user_kw or {}))
    live(phone)
    await pending_row(db, user_id)
    if setup:
        await setup(user_id)
    sender_module._hold_logged.clear()
    with caplog.at_level(logging.INFO, logger="wi_nudges.deadlines.sender"):
        stats = await run(FakeSender(), now)
    return stats, [r.getMessage() for r in caplog.records if "held" in r.getMessage()]


async def test_a_suggestion_held_for_the_send_hours_says_so_with_the_local_time(db, make_user, live, caplog, send_window):
    stats, lines = await held_reasons(db, make_user, live, caplog, now=datetime(2026, 10, 29, 12, 0, tzinfo=timezone.utc))
    assert stats.held_reasons == {"outside_send_hours": 1}
    assert "reason=outside_send_hours" in lines[0] and "local_time=05:00" in lines[0] and "tz=America/Los_Angeles" in lines[0]


async def test_a_suggestion_held_for_the_window_says_when_the_user_last_wrote(db, make_user, live, caplog):
    stats, lines = await held_reasons(db, make_user, live, caplog, user_kw=dict(window_open=False))
    assert stats.held_reasons == {"whatsapp_window_closed": 1} and "last_message_from_user=never" in lines[0]


async def test_each_hold_reason_is_counted(db, make_user, live, caplog):
    async def opt_out(user_id):
        async with db.session() as session:
            (await session.get(NudgePreference, user_id)).opted_out_at = NOW

    stats, lines = await held_reasons(db, make_user, live, caplog, setup=opt_out)
    assert stats.held_reasons == {"not_opted_in": 1} and "reason=not_opted_in" in lines[0]


async def test_the_same_hold_is_logged_once_not_every_twenty_seconds(db, make_user, live, caplog):
    import logging
    user_id, phone = await make_user(window_open=False)
    live(phone)
    await pending_row(db, user_id)
    from wi_nudges.deadlines import sender as sender_module
    sender_module._hold_logged.clear()
    with caplog.at_level(logging.INFO, logger="wi_nudges.deadlines.sender"):
        for _ in range(5):
            await run(FakeSender())
    assert len([r for r in caplog.records if "held" in r.getMessage()]) == 1


async def test_a_hold_log_never_contains_email_content(db, make_user, live, caplog):
    _, lines = await held_reasons(db, make_user, live, caplog, user_kw=dict(window_open=False))
    assert lines and not any(word in lines[0] for word in ("Acme", "84.20", "payment"))


# ---------------------------------------- never cut into a conversation (the Diwali incident)

async def test_a_message_that_opens_the_window_does_not_trigger_a_question_mid_conversation(db, make_user, live, monkeypatch):
    """The incident: a suggestion waited for days because the window was closed. The user's
    own message ("tell me about Diwali") opened it, and the worker sent the question 20 seconds
    later, in the middle of their conversation."""
    monkeypatch.setattr(get_config(), "deadline_conversation_idle_seconds", 240)
    user_id, phone = await make_user(window_open=False)
    live(phone)
    await pending_row(db, user_id)
    sender = FakeSender()
    await run(sender, NOW - timedelta(hours=30))                       # waits, window closed
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = NOW   # they message Wi
    stats = await run(sender, NOW + timedelta(seconds=20))             # the worker's next pass
    assert sender.calls == [] and stats.held_reasons == {"conversation_active": 1}
    await run(sender, NOW + timedelta(seconds=200))
    assert sender.calls == []                                           # still mid-conversation
    await run(sender, NOW + timedelta(seconds=300))                     # a quiet gap
    assert len(sender.calls) == 1 and (await only_row(db)).status == "OPEN"


async def test_every_new_message_pushes_the_question_back_again(db, make_user, live, monkeypatch):
    monkeypatch.setattr(get_config(), "deadline_conversation_idle_seconds", 240)
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    sender = FakeSender()
    for minute in range(1, 6):                                          # a message every minute
        async with db.session() as session:
            (await session.get(NudgePreference, user_id)).last_inbound_at = NOW + timedelta(minutes=minute)
        await run(sender, NOW + timedelta(minutes=minute, seconds=30))
    assert sender.calls == []
    await run(sender, NOW + timedelta(minutes=5, seconds=300))
    assert len(sender.calls) == 1


async def test_the_default_conversation_gap_is_a_few_minutes():
    from wi_nudges.config import NudgesConfig
    assert 120 <= NudgesConfig().deadline_conversation_idle_seconds <= 600


# ---------------------------------------- a time zone the user never confirmed is trusted less

async def _with_zone_source(db, user_id, source):
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).timezone_source = source


PDT_8_30_AM = datetime(2026, 10, 29, 15, 30, tzinfo=timezone.utc)
PDT_NOON = datetime(2026, 10, 29, 19, 0, tzinfo=timezone.utc)


async def _open_window_at(db, user_id, when):
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = when - timedelta(minutes=10)


@pytest.mark.parametrize("source", ["calendar", None])
async def test_a_guessed_zone_gets_the_narrower_send_hours(db, make_user, live, source, send_window):
    """Sent at 11:31 PM Eastern because the stored zone was Pacific (a Calendar guess)."""
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    await _with_zone_source(db, user_id, source)
    await _open_window_at(db, user_id, PDT_8_30_AM)
    sender = FakeSender()
    stats = await run(sender, PDT_8_30_AM)                              # fine for a confirmed zone, too early for a guess
    assert sender.calls == [] and stats.held_reasons == {"outside_send_hours": 1}
    await _open_window_at(db, user_id, PDT_NOON)
    await run(sender, PDT_NOON)
    assert len(sender.calls) == 1


async def test_a_confirmed_zone_keeps_the_full_send_hours_and_no_zone_label(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    await _open_window_at(db, user_id, PDT_8_30_AM)
    sender = FakeSender()
    await run(sender, PDT_8_30_AM)
    assert len(sender.calls) == 1 and "Pacific" not in sender.calls[0][2] and "time zone" not in sender.calls[0][2]


# Every way a user states a zone (a reminder answer, the website, WhatsApp) is
# stored with source "user" on the one users.timezone.
@pytest.mark.parametrize("source", ["user"])
async def test_every_user_stated_zone_counts_as_confirmed(db, make_user, live, source):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    await _with_zone_source(db, user_id, source)
    await _open_window_at(db, user_id, PDT_8_30_AM)
    sender = FakeSender()
    await run(sender, PDT_8_30_AM)
    assert len(sender.calls) == 1 and "Pacific" not in sender.calls[0][2]


async def test_a_guessed_zone_is_named_in_the_question_so_a_wrong_guess_is_visible(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await pending_row(db, user_id)
    await _with_zone_source(db, user_id, "calendar")
    sender = FakeSender()
    await run(sender, NOW)
    body = sender.calls[0][2]
    assert "at 9:00 AM Pacific time (say \"change my time zone\" if that is wrong)?" in body
    assert "Acme Electric" in body


async def test_a_guessed_zone_is_also_named_in_the_template_variable(db, make_user, live, monkeypatch):
    monkeypatch.setattr(get_config(), "deadline_templates_approved", True)
    user_id, phone = await make_user(window_open=False)
    live(phone)
    await pending_row(db, user_id)
    await _with_zone_source(db, user_id, "calendar")
    sender = FakeSender()
    await run(sender, NOW)
    assert sender.calls[0][3] == ["a payment due Saturday, November 14", "on Friday, November 13 at 9:00 AM Pacific time"]
