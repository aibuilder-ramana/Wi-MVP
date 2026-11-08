"""Saying yes, no, or "details": one reminder, created atomically, private;
every other state answers sensibly."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from wi_common.config import get_settings
from wi_common.db.models import Nudge, NudgeAuditEvent, NudgeOccurrence, PendingAgentAction
from wi_nudges import delivery, payloads, repository as repo, service
from wi_nudges.config import get_config
from wi_nudges.deadlines import answers, intake, sender as dl
from wi_nudges.schemas import NudgeCommand, NudgeContext, NudgeStatus

from .conftest import FakeSender
from .deadline_helpers import FakeLlm, add_email, only_row, update_row
from .helpers import NOW, get_occurrence_row

pytestmark = pytest.mark.asyncio
ANSWERS = ["yes", "Yes", "YES!", "yeah", "ok", "okay.", "sure", "yes please", "go ahead", "no", "No.", "nope",
           "no thanks", "not now", "details", "Details?", "why", "what is this", "what's this about", "more info"]


@pytest.fixture
def live(monkeypatch):
    def turn_on(*phones):
        flags = get_settings().feature_flags
        monkeypatch.setattr(flags, "nudges_deadlines_enabled", True)
        monkeypatch.setattr(flags, "nudges_deadlines_phone_allowlist", ",".join(phones))
        monkeypatch.setattr(flags, "nudges_deadlines_send_enabled", True)
    return turn_on


async def asked(db, make_user, live, **kw):
    """A user who has been sent the question: returns (user_id, phone, suggestion row, pending action)."""
    user_id, phone = await make_user(**kw)
    live(phone)
    event = await add_email(db, user_id)
    await intake.handle(event, event.content, FakeLlm(), "m", NOW)
    await dl.run_once(FakeSender(), "w1", NOW)
    row = await only_row(db)
    async with db.session() as session:
        pending = await session.get(PendingAgentAction, row.pending_action_id)
    return user_id, phone, row, pending


async def tap(user_id, phone, pending_id, arg, wamid="wamid.tap.1", now=NOW):
    return await service.handle_tap(user_id, phone, payloads.encode("cf", str(pending_id), arg), wamid, now)


async def typed(user_id, phone, text, wamid="wamid.in.1", now=NOW):
    return await service.handle_deadline_reply(user_id, phone, text, wamid, now)


async def nudges(db, user_id):
    async with db.session() as session:
        return list((await session.execute(select(Nudge).where(Nudge.user_id == user_id))).scalars().all())


async def occurrences_of(db, user_id):
    async with db.session() as session:
        return list((await session.execute(select(NudgeOccurrence).where(NudgeOccurrence.user_id == user_id))).scalars().all())


async def pending_status(db, pending_id):
    async with db.session() as session:
        return (await session.get(PendingAgentAction, pending_id)).status.value


# ---------------------------------------------------------------- classifying

@pytest.mark.parametrize("text,expected", [
    ("yes", "y"), ("Yes", "y"), ("YES!", "y"), ("yeah", "y"), ("ok", "y"), ("sure", "y"), ("yes please", "y"),
    ("no", "n"), ("No.", "n"), ("nope", "n"), ("no thanks", "n"), ("not now", "n"),
    ("details", "d"), ("Details?", "d"), ("why", "d"), ("what is this", "d"), ("more info", "d"),
    ("yes and remind me to call Mom", None), ("what's the weather", None), ("", None), ("remind me tomorrow", None),
    ("no, I meant Tuesday", None), ("yes 3pm", None),
])
async def test_only_a_bare_answer_counts(text, expected):
    assert answers.classify_reply(text) == expected
    assert service.is_deadline_reply_candidate(text) is (expected is not None)


# ------------------------------------------------------------------------ yes

async def test_a_tapped_yes_creates_exactly_one_private_reminder_for_the_day_before(db, make_user, live):
    user_id, phone, row, pending = await asked(db, make_user, live)
    reply = await tap(user_id, phone, pending.id, "y")
    assert reply.status == NudgeStatus.COMPLETED and reply.text == "Done. I'll remind you on Friday, November 13 at 9:00 AM."
    [nudge] = await nudges(db, user_id)
    assert (nudge.source, nudge.privacy_mode, nudge.kind, nudge.state) == ("deadline_email", "private", "todo", "ACTIVE")
    assert nudge.title == "Payment to Acme Electric ($84.20), due Sat Nov 14" and nudge.recurrence is None
    assert nudge.tz == "America/Los_Angeles"
    [occurrence] = await occurrences_of(db, user_id)
    assert occurrence.due_at == datetime(2026, 11, 13, 17, 0, tzinfo=timezone.utc) and occurrence.state == "SCHEDULED"
    assert occurrence.next_fire_at == occurrence.due_at
    row = await only_row(db)
    assert (row.status, row.nudge_id, row.answered_at) == ("ACCEPTED", nudge.id, NOW)
    assert await pending_status(db, pending.id) == "EXECUTED"
    assert reply.nudge_id == str(nudge.id) and reply.occurrence_ids == [str(occurrence.id)]


async def test_accepting_writes_an_audit_event_tying_the_reminder_to_the_suggestion(db, make_user, live):
    user_id, phone, row, pending = await asked(db, make_user, live)
    await tap(user_id, phone, pending.id, "y")
    async with db.session() as session:
        events = list((await session.execute(select(NudgeAuditEvent).where(NudgeAuditEvent.user_id == user_id))).scalars().all())
    [created] = [e for e in events if e.event == "created"]
    assert created.detail == {"source": "deadline_email", "suggestion_id": str(row.id)} and created.after_state == "SCHEDULED"


async def test_the_confirmation_names_neither_the_payee_nor_the_amount(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    text = (await tap(user_id, phone, pending.id, "y")).text
    assert "Acme" not in text and "84" not in text and "$" not in text


@pytest.mark.parametrize("word", ["yes", "Yes", "YES!", "yeah", "ok", "sure", "yes please", "go ahead"])
async def test_a_typed_yes_does_the_same_thing(db, make_user, live, word):
    user_id, phone, _, pending = await asked(db, make_user, live)
    reply = await typed(user_id, phone, word)
    assert reply.text == "Done. I'll remind you on Friday, November 13 at 9:00 AM."
    assert len(await nudges(db, user_id)) == 1 and (await only_row(db)).status == "ACCEPTED"


async def test_a_typed_yes_works_a_day_after_the_30_minute_confirmations_would_have_lapsed(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    assert pending.expires_at - NOW == timedelta(hours=24)
    reply = await typed(user_id, phone, "yes", now=NOW + timedelta(hours=23, minutes=59))
    assert reply.status == NudgeStatus.COMPLETED and len(await nudges(db, user_id)) == 1


async def test_a_yes_after_24_hours_is_refused_cleanly(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    later = NOW + timedelta(hours=24, minutes=1)
    assert await typed(user_id, phone, "yes", now=later) is None                         # no live pending: the agent answers
    reply = await tap(user_id, phone, pending.id, "y", now=later)
    assert reply.status == NudgeStatus.NOT_FOUND and "expired" in reply.text
    assert await nudges(db, user_id) == []
    row = await only_row(db)
    assert (row.status, row.last_error_code) == ("EXPIRED", "no_reply")
    assert await pending_status(db, pending.id) == "EXPIRED"


async def test_a_repeated_tap_does_not_create_a_second_reminder(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    first = await tap(user_id, phone, pending.id, "y", wamid="wamid.tap.1")
    again = await tap(user_id, phone, pending.id, "y", wamid="wamid.tap.2")
    assert first.status == again.status == NudgeStatus.COMPLETED
    assert again.text.startswith("Already set. I'll remind you")
    assert len(await nudges(db, user_id)) == 1 and len(await occurrences_of(db, user_id)) == 1


async def test_a_redelivered_tap_replays_the_stored_reply(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    first = await tap(user_id, phone, pending.id, "y", wamid="wamid.tap.1")
    replay = await tap(user_id, phone, pending.id, "y", wamid="wamid.tap.1")
    assert replay == first and len(await nudges(db, user_id)) == 1


async def test_a_redelivered_typed_yes_creates_one_reminder(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    first = await typed(user_id, phone, "yes", wamid="wamid.in.9")
    replay = await typed(user_id, phone, "yes", wamid="wamid.in.9")
    assert replay == first and len(await nudges(db, user_id)) == 1


async def test_the_reminder_time_is_rechecked_when_the_user_says_yes(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    nov13_noon = datetime(2026, 11, 13, 20, 0, tzinfo=timezone.utc)                     # the 9 AM slot has passed; due tomorrow
    async with db.session() as session:
        from wi_common.db.models import NudgePreference
        (await session.get(NudgePreference, user_id)).last_inbound_at = nov13_noon
    await update_row(db, (await only_row(db)).id, expires_at=nov13_noon + timedelta(hours=5))
    async with db.session() as session:
        (await session.get(PendingAgentAction, pending.id)).expires_at = nov13_noon + timedelta(hours=5)
    reply = await tap(user_id, phone, pending.id, "y", now=nov13_noon)
    assert reply.text == "Done. I'll remind you this evening at 6:00 PM."
    [occurrence] = await occurrences_of(db, user_id)
    assert occurrence.due_at == datetime(2026, 11, 14, 2, 0, tzinfo=timezone.utc)


async def test_a_yes_when_no_reminder_time_is_left_says_so_and_creates_nothing(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    late = datetime(2026, 11, 14, 5, 30, tzinfo=timezone.utc)                           # 9:30 PM Pacific on the 13th
    async with db.session() as session:
        (await session.get(PendingAgentAction, pending.id)).expires_at = late + timedelta(hours=1)
    await update_row(db, (await only_row(db)).id, expires_at=late + timedelta(hours=1))
    reply = await tap(user_id, phone, pending.id, "y", now=late)
    assert reply.status == NudgeStatus.CONFLICT and "too close" in reply.text
    assert await nudges(db, user_id) == [] and (await only_row(db)).status == "EXPIRED"


# ------------------------------------------------------------------------- no

@pytest.mark.parametrize("how", ["tap", "typed"])
async def test_no_closes_the_question_without_a_reminder(db, make_user, live, how):
    user_id, phone, _, pending = await asked(db, make_user, live)
    reply = await (tap(user_id, phone, pending.id, "n") if how == "tap" else typed(user_id, phone, "no thanks"))
    assert reply.text == "Okay, no reminder." and await nudges(db, user_id) == []
    row = await only_row(db)
    assert (row.status, row.answered_at, row.nudge_id) == ("DECLINED", NOW, None)
    assert await pending_status(db, pending.id) == "CANCELLED"


async def test_a_yes_after_a_no_is_not_silently_turned_into_a_reminder(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    await tap(user_id, phone, pending.id, "n")
    reply = await tap(user_id, phone, pending.id, "y", wamid="wamid.tap.2")
    assert reply.status == NudgeStatus.CONFLICT and await nudges(db, user_id) == []
    assert (await tap(user_id, phone, pending.id, "n", wamid="wamid.tap.3")).text == "Okay, no reminder."


async def test_a_no_after_yes_does_not_cancel_the_reminder(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    await tap(user_id, phone, pending.id, "y")
    reply = await tap(user_id, phone, pending.id, "n", wamid="wamid.tap.2")
    assert reply.status == NudgeStatus.CONFLICT and "already set" in reply.text
    assert len(await nudges(db, user_id)) == 1 and (await nudges(db, user_id))[0].state == "ACTIVE"


# --------------------------------------------------------------------- details

async def test_details_shows_the_sender_the_date_and_the_quote_and_keeps_the_question_open(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    reply = await typed(user_id, phone, "details")
    assert reply.status == NudgeStatus.NEEDS_CONFIRMATION
    assert reply.text == (
        "This came from an Acme Electric email received Oct 29. It says: "
        "\"Your payment of $84.20 is due by November 14, 2026\" "
        "Want a reminder on Friday, November 13 at 9:00 AM? Reply YES or NO."
    )
    assert [b.title for b in reply.buttons] == ["Yes, remind me", "No thanks"]
    assert [payloads.decode(b.id).arg for b in reply.buttons] == ["y", "n"]
    assert (await only_row(db)).status == "OPEN" and await pending_status(db, pending.id) == "PENDING"
    assert await nudges(db, user_id) == []
    assert (await typed(user_id, phone, "yes", wamid="wamid.in.2")).status == NudgeStatus.COMPLETED


async def test_details_by_tap_is_the_same(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    reply = await tap(user_id, phone, pending.id, "d")
    assert reply.text.startswith("This came from an Acme Electric email") and (await only_row(db)).status == "OPEN"


async def test_details_after_the_question_closed_does_not_leak_the_email(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    await tap(user_id, phone, pending.id, "n")
    reply = await tap(user_id, phone, pending.id, "d", wamid="wamid.tap.2")
    assert "Acme" not in reply.text and "84.20" not in reply.text


# --------------------------------------------------------------------- routing

async def test_a_bare_yes_with_nothing_waiting_goes_to_the_agent(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    assert await typed(user_id, phone, "yes") is None


async def test_a_longer_message_is_never_taken_as_an_answer(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    assert await typed(user_id, phone, "yes and remind me to call Mom") is None
    assert await nudges(db, user_id) == [] and (await only_row(db)).status == "OPEN"


async def test_when_an_email_draft_is_also_waiting_the_agents_own_arbitration_decides(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    async with db.session() as session:
        session.add(PendingAgentAction(
            user_id=user_id, kind="send_email", payload={"to": "a@b.c", "subject": "hi"}, status="PENDING",
            expires_at=NOW + timedelta(minutes=30),
        ))
    assert await typed(user_id, phone, "yes") is None
    assert (await only_row(db)).status == "OPEN"


async def test_the_model_path_also_resolves_it_when_the_agent_calls_confirm(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    reply = await service.handle_command(
        NudgeContext(user_id, phone, "wamid.in.5", NOW), NudgeCommand(action="confirm", request="yes"))
    assert reply.status == NudgeStatus.COMPLETED and len(await nudges(db, user_id)) == 1


async def test_a_tap_from_another_user_cannot_answer_my_question(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    other_id, other_phone = await make_user()
    reply = await tap(other_id, other_phone, pending.id, "y")
    assert reply.status == NudgeStatus.NOT_FOUND and await nudges(db, other_id) == [] and (await only_row(db)).status == "OPEN"


async def test_a_suggestion_cannot_be_resolved_through_a_forged_pending_action(db, make_user, live):
    user_id, phone, row, pending = await asked(db, make_user, live)
    other_id, other_phone = await make_user()
    async with db.session() as session:
        forged = repo.add_pending(session, other_id, "nudge_deadline_suggestion", {"suggestion_id": str(row.id)}, NOW + timedelta(hours=1))
        forged_id = forged.id
    reply = await tap(other_id, other_phone, forged_id, "y")
    assert reply.status == NudgeStatus.NOT_FOUND and await nudges(db, other_id) == []


# ------------------------------------------------------------------ atomicity

async def test_if_creating_the_reminder_fails_nothing_is_half_done(db, make_user, live, monkeypatch):
    user_id, phone, _, pending = await asked(db, make_user, live)

    async def boom(*args, **kwargs):
        raise RuntimeError("database error mid-way")

    monkeypatch.setattr(repo, "create_occurrence", boom)
    with pytest.raises(RuntimeError):
        await tap(user_id, phone, pending.id, "y")
    monkeypatch.undo()
    assert await nudges(db, user_id) == [] and await occurrences_of(db, user_id) == []
    row = await only_row(db)
    assert (row.status, row.nudge_id, row.answered_at) == ("OPEN", None, None)
    assert await pending_status(db, pending.id) == "PENDING"
    async with db.session() as session:
        events = list((await session.execute(select(NudgeAuditEvent).where(NudgeAuditEvent.event == "created"))).scalars().all())
    assert events == []


async def test_after_a_failed_attempt_the_user_can_simply_answer_again(db, make_user, live, monkeypatch):
    user_id, phone, _, pending = await asked(db, make_user, live)
    real = repo.create_occurrence

    async def boom(*args, **kwargs):
        raise RuntimeError("blip")

    monkeypatch.setattr(repo, "create_occurrence", boom)
    with pytest.raises(RuntimeError):
        await tap(user_id, phone, pending.id, "y")
    monkeypatch.setattr(repo, "create_occurrence", real)
    assert (await tap(user_id, phone, pending.id, "y", wamid="wamid.tap.2")).status == NudgeStatus.COMPLETED
    assert len(await nudges(db, user_id)) == 1


# ------------------------------------------- the accepted reminder is a Phase 1 one

async def test_the_reminder_fires_as_the_generic_private_message_with_the_usual_buttons(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    await tap(user_id, phone, pending.id, "y")
    sender = FakeSender()
    fire_time = datetime(2026, 11, 13, 17, 0, 30, tzinfo=timezone.utc)
    async with db.session() as session:
        from wi_common.db.models import NudgePreference
        (await session.get(NudgePreference, user_id)).last_inbound_at = fire_time
    stats = await delivery.run_once(sender, "w1", fire_time)
    assert stats.sent == 1
    kind, to, body, buttons = sender.calls[0]
    assert (kind, body) == ("session", "You have a reminder from Wi. Tap Ask Wi to see it.")
    assert "Acme" not in body and "84" not in body
    assert [b["title"] for b in buttons] == ["Done", "Snooze", "Ask Wi"]


async def test_outside_the_window_the_private_reminder_uses_the_generic_template_text(db, make_user, live, monkeypatch):
    user_id, phone, _, pending = await asked(db, make_user, live)
    await tap(user_id, phone, pending.id, "y")
    monkeypatch.setattr(get_config(), "templates_approved", True)
    sender = FakeSender()
    await delivery.run_once(sender, "w1", datetime(2026, 11, 13, 17, 0, 30, tzinfo=timezone.utc))
    kind, to, name, params, _ = sender.calls[0]
    assert kind == "template" and params == ["something you asked me to remind you about"]


async def test_done_and_snooze_work_on_it_like_any_reminder(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    await tap(user_id, phone, pending.id, "y")
    fire_time = datetime(2026, 11, 13, 17, 0, 30, tzinfo=timezone.utc)
    sender = FakeSender()
    await delivery.run_once(sender, "w1", fire_time)
    [occurrence] = await occurrences_of(db, user_id)
    snoozed = await service.handle_tap(user_id, phone, payloads.encode("snzto", str(occurrence.id), "1h"), "wamid.t5", fire_time)
    assert snoozed.status == NudgeStatus.COMPLETED
    done = await service.handle_tap(user_id, phone, payloads.encode("done", str(occurrence.id)), "wamid.t6", fire_time)
    assert "done" in done.text.lower() and (await get_occurrence_row(db, occurrence.id)).state == "DONE"


async def test_ask_wi_still_reveals_the_stored_title(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    await tap(user_id, phone, pending.id, "y")
    [occurrence] = await occurrences_of(db, user_id)
    reply = await service.handle_tap(user_id, phone, payloads.encode("ask", str(occurrence.id)), "wamid.t7", NOW)
    assert "Payment to Acme Electric ($84.20), due Sat Nov 14" in reply.text


async def test_why_did_you_remind_me_names_the_email(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    await tap(user_id, phone, pending.id, "y")
    reply = await service.handle_command(
        NudgeContext(user_id, phone, "wamid.in.8", NOW), NudgeCommand(action="list", request="why did you remind me about that", target_text="Acme"))
    assert "after an email from Acme Electric (received Oct 29) mentioned the deadline" in reply.text


@pytest.mark.parametrize("status", ["EXPIRED", "FAILED", "PENDING", "SUPPRESSED"])
async def test_an_answer_to_a_question_that_is_not_open_reveals_nothing(db, make_user, live, status):
    user_id, phone, row, pending = await asked(db, make_user, live)
    await update_row(db, row.id, status=status)
    for arg in ("d", "y", "n"):
        reply = await tap(user_id, phone, pending.id, arg, wamid=f"wamid.tap.{arg}")
        assert reply.status == NudgeStatus.NOT_FOUND and "expired" in reply.text
        assert "Acme" not in reply.text and "84.20" not in reply.text
    assert await nudges(db, user_id) == [] and (await only_row(db)).status == status



# --------------------------------------------- which waiting question a bare yes answers

async def test_an_older_unrelated_question_does_not_swallow_a_yes_to_the_deadline_question(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    event = await add_email(db, user_id)
    await intake.handle(event, event.content, FakeLlm(), "m", NOW)
    await dl.run_once(FakeSender(), "w1", NOW + timedelta(seconds=5))
    assert (await only_row(db)).status == "OPEN"
    async with db.session() as session:                                  # an email draft asked BEFORE the deadline question
        session.add(PendingAgentAction(                                  # (a question is no longer sent while one is waiting, so it is backdated)
            user_id=user_id, kind="send_email", payload={"to": "a@b.c", "subject": "hi"}, status="PENDING",
            expires_at=NOW + timedelta(hours=2), created_at=NOW - timedelta(hours=1),
        ))
    reply = await typed(user_id, phone, "yes", now=NOW + timedelta(minutes=1))
    assert reply is not None and reply.text.startswith("Done.") and len(await nudges(db, user_id)) == 1


async def test_a_question_asked_after_the_deadline_one_gets_the_yes(db, make_user, live, caplog):
    import logging
    user_id, phone, _, pending = await asked(db, make_user, live)
    async with db.session() as session:
        session.add(PendingAgentAction(
            user_id=user_id, kind="send_email", payload={"to": "a@b.c", "subject": "hi"}, status="PENDING",
            expires_at=NOW + timedelta(hours=2),
        ))
    with caplog.at_level(logging.INFO, logger="wi_nudges.service"):
        assert await typed(user_id, phone, "yes") is None
    assert any("reason=newer_pending_of_another_kind" in r.getMessage() for r in caplog.records)
    assert await nudges(db, user_id) == [] and (await only_row(db)).status == "OPEN"


async def test_nothing_waiting_is_logged_as_the_reason_a_yes_went_to_the_agent(db, make_user, live, caplog):
    import logging
    user_id, phone = await make_user()
    with caplog.at_level(logging.INFO, logger="wi_nudges.service"):
        assert await typed(user_id, phone, "yes") is None
    assert any("reason=no_open_question" in r.getMessage() for r in caplog.records)


async def test_a_guessed_zone_is_named_in_details_and_in_the_confirmation(db, make_user, live):
    user_id, phone, _, pending = await asked(db, make_user, live)
    async with db.session() as session:
        from wi_common.db.models import NudgePreference
        (await session.get(NudgePreference, user_id)).timezone_source = "calendar"
    assert "9:00 AM Pacific time" in (await typed(user_id, phone, "details")).text
    assert (await typed(user_id, phone, "yes", wamid="wamid.in.2")).text == "Done. I'll remind you on Friday, November 13 at 9:00 AM Pacific time."
