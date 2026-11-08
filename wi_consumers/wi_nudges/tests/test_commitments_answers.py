"""Answering a commitment question: yes (one reminder, source commitment_email),
no, details, "don't suggest again" and its undo, late answers, "why", and the
whole path from a Kafka message to a reminder that fires."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from wi_common.db.models import Nudge, NudgeAuditEvent, NudgeOccurrence, NudgePreference, PendingAgentAction
from wi_common.events import log as event_log
from wi_nudges import delivery, ingestion_consumer, payloads, service
from wi_nudges.commitments import intake as cm
from wi_nudges.deadlines import answers, intake as dl_intake, sender as dl
from wi_nudges.schemas import NudgeCommand, NudgeContext

from .commitment_helpers import commitment_json, sent_text
from .conftest import FakeSender
from .deadline_helpers import FakeLlm, add_email, only_row, rows
from .helpers import NOW
from .test_commitments_delivery import live, promise  # noqa: F401  (live is a fixture)

pytestmark = pytest.mark.asyncio


async def asked(db, make_user, live, body=None, answer=None, **kw):
    user_id, phone = await make_user(**kw)
    live(phone)
    await promise(db, user_id, body=body, answer=answer)
    await dl.run_once(FakeSender(), "w1", NOW)
    row = await only_row(db)
    async with db.session() as session:
        pending = await session.get(PendingAgentAction, row.pending_action_id)
    return user_id, phone, row, pending


async def typed(user_id, phone, text, wamid="wamid.in.1", now=NOW):
    return await service.handle_deadline_reply(user_id, phone, text, wamid, now)


async def tap(user_id, phone, pending_id, arg, wamid="wamid.tap.1", now=NOW):
    return await service.handle_tap(user_id, phone, payloads.encode("cf", str(pending_id), arg), wamid, now)


async def nudges(db, user_id):
    async with db.session() as session:
        return list((await session.execute(select(Nudge).where(Nudge.user_id == user_id))).scalars().all())


# ---------------------------------------------------------------------- yes

async def test_yes_creates_one_reminder_that_names_the_person(db, make_user, live):
    user_id, phone, row, pending = await asked(db, make_user, live)
    reply = await typed(user_id, phone, "Yes")
    assert reply.text == "Done. I'll remind you on Sunday, November 1 at 9:00 AM."
    (nudge,) = await nudges(db, user_id)
    assert nudge.title == "Follow up with Sarah Chen, due Mon Nov 2" and nudge.source == "commitment_email"
    assert nudge.privacy_mode is None                       # the user's own reminder-privacy setting applies
    async with db.session() as session:
        occurrences = list((await session.execute(select(NudgeOccurrence))).scalars().all())
        audit = list((await session.execute(select(NudgeAuditEvent).where(NudgeAuditEvent.event == "created"))).scalars().all())
        stored_pending = await session.get(PendingAgentAction, pending.id)
    assert len(occurrences) == 1 and occurrences[0].due_at == datetime(2026, 11, 1, 17, 0, tzinfo=timezone.utc)
    assert audit[0].detail == {"source": "commitment_email", "suggestion_id": str(row.id)}
    assert stored_pending.status.value == "EXECUTED"
    final = await only_row(db)
    assert (final.status, final.nudge_id) == ("ACCEPTED", nudge.id)


async def test_a_tapped_yes_does_the_same_and_a_repeat_changes_nothing(db, make_user, live):
    user_id, phone, row, pending = await asked(db, make_user, live)
    assert (await tap(user_id, phone, pending.id, "y")).text.startswith("Done.")
    assert (await tap(user_id, phone, pending.id, "y", wamid="wamid.tap.2")).text.startswith("Already set.")
    assert len(await nudges(db, user_id)) == 1


async def test_a_sensitive_promise_becomes_a_private_reminder(db, make_user, live):
    body = "I'll send the invoice for $500 by Monday."
    user_id, phone, _, _ = await asked(db, make_user, live, body=body, answer=commitment_json(evidence=body))
    await typed(user_id, phone, "yes")
    (nudge,) = await nudges(db, user_id)
    assert nudge.privacy_mode == "private"


# ----------------------------------------------------------------- no, details

async def test_no_declines_and_that_promise_is_never_offered_again(db, make_user, live):
    user_id, phone, row, pending = await asked(db, make_user, live)
    assert (await typed(user_id, phone, "no")).text == "Okay, no reminder."
    assert (await only_row(db)).status == "DECLINED" and await nudges(db, user_id) == []
    again = await add_email_like(db, user_id, "t1")
    assert again == "same_commitment"


async def add_email_like(db, user_id, thread):
    from .commitment_helpers import add_sent
    event = await add_sent(db, user_id, thread_id=thread)
    return await cm.handle(event, event.content, FakeLlm(default=commitment_json()), "m", NOW + timedelta(minutes=30))


async def test_details_shows_the_email_and_the_question_stays_open(db, make_user, live):
    user_id, phone, row, pending = await asked(db, make_user, live)
    reply = await typed(user_id, phone, "details")
    assert reply.text == (
        "Email to Sarah Chen, subject “Proposal”, sent Thu, Oct 29 at 1:00 PM. You wrote: “I'll send the proposal by Monday.” "
        "I read “by Monday” as Monday, November 2. Want a reminder on Sunday, November 1 at 9:00 AM? Reply YES or NO.")
    assert [b.title for b in reply.buttons] == ["Yes, remind me", "No thanks"]
    assert (await only_row(db)).status == "OPEN"
    assert (await typed(user_id, phone, "yes", wamid="wamid.in.2")).text.startswith("Done.")


# ------------------------------------------------------------ don't suggest again

@pytest.mark.parametrize("text", ["don't suggest again", "Don't suggest again.", "stop suggesting", "no more suggestions"])
async def test_dont_suggest_again_turns_the_category_off_and_says_how_to_undo(db, make_user, live, text):
    user_id, phone, row, pending = await asked(db, make_user, live)
    reply = await typed(user_id, phone, text)
    assert reply.text == 'Got it. No more suggestions about things you promised in email. Say "suggest promises again" to turn them back on.'
    assert (await only_row(db)).status == "DECLINED" and await nudges(db, user_id) == []
    async with db.session() as session:
        assert (await session.get(PendingAgentAction, pending.id)).status.value == "CANCELLED"
    from .commitment_helpers import add_sent
    event = await add_sent(db, user_id, thread_id="t9")
    fake = FakeLlm(default=commitment_json())
    assert await cm.handle(event, event.content, fake, "m", NOW + timedelta(hours=1)) == "suppressed_category" and fake.calls == []


async def test_the_dont_suggest_again_button_does_the_same(db, make_user, live):
    user_id, phone, row, pending = await asked(db, make_user, live)
    reply = await tap(user_id, phone, pending.id, "s")
    assert "No more suggestions about things you promised" in reply.text and (await only_row(db)).status == "DECLINED"


async def test_stop_and_resume_work_any_time_with_no_question_open(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    off = await typed(user_id, phone, "stop suggesting promises")
    assert off.text.startswith("Got it. No more suggestions about things you promised")
    async with db.session() as session:
        from wi_nudges.commitments import store
        assert await store.is_suppressed(session, user_id, "commitment") and not await store.is_suppressed(session, user_id, "deadline")
    on = await typed(user_id, phone, "suggest promises again", wamid="wamid.in.2")
    assert on.text == "Okay, I'll suggest reminders for things you promise in email again."
    async with db.session() as session:
        assert not await store.is_suppressed(session, user_id, "commitment")
    assert (await typed(user_id, phone, "stop suggesting promises", wamid="wamid.in.1")).text == off.text      # a redelivery replays


async def test_the_deadline_category_has_its_own_switch_and_intake_honours_it(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone, deadlines=True)
    await typed(user_id, phone, "stop suggesting deadlines")
    event = await add_email(db, user_id)
    fake = FakeLlm()
    assert await dl_intake.handle(event, event.content, fake, "m", NOW) == "suppressed_category" and fake.calls == []
    await typed(user_id, phone, "suggest deadlines again", wamid="wamid.in.2")
    assert await dl_intake.handle(event, event.content, fake, "m", NOW) == "stored"


# --------------------------------------------------------------- late answers

async def test_a_late_yes_to_a_question_that_was_replaced_is_told_it_is_out_of_date(db, make_user, live):
    user_id, phone, row, pending = await asked(db, make_user, live)
    new_body = "Sorry, I'll send it Tuesday instead."
    from .commitment_helpers import add_sent
    event = await add_sent(db, user_id, content=sent_text(body=new_body), thread_id="t1")      # the same thread as the question
    answer = commitment_json(evidence=new_body, due_expression="Tuesday", due_date_guess="2026-11-03")
    assert await cm.handle(event, event.content, FakeLlm(default=answer), "m", NOW + timedelta(minutes=30)) == "stored"
    reply = await tap(user_id, phone, pending.id, "y", now=NOW + timedelta(minutes=40))
    assert reply.text.startswith("That question is out of date") and await nudges(db, user_id) == []
    old, new = await rows(db)
    assert (old.status, old.suppressed_reason) == ("SUPPRESSED", "replaced") and new.status == "PENDING"


@pytest.mark.parametrize("text,expected", [
    ("yes", "y"), ("no", "n"), ("don't", "n"), ("details", "d"),
    ("don't suggest again", "s"), ("Stop suggesting!", "s"), ("stop asking me", "s"), ("no more suggestions", "s"),
    ("stop suggesting promises", "s"), ("do not suggest again", "s"),
    ("don't forget to call mom", None), ("suggest a restaurant", None), ("stop", None),
])
async def test_typed_answers_are_classified_without_catching_ordinary_sentences(text, expected):
    assert answers.classify_reply(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("stop suggesting promises", ("off", "commitment")), ("Stop suggesting deadlines.", ("off", "deadline")),
    ("suggest promises again", ("on", "commitment")), ("suggest deadlines again", ("on", "deadline")),
    ("suggest promises", None), ("stop suggesting", None),
])
async def test_toggles_are_classified(text, expected):
    assert answers.classify_toggle(text) == expected


# ---------------------------------------------------------------------- why

async def test_why_did_you_remind_me_names_the_email_and_the_quote(db, make_user, live):
    user_id, phone, _, _ = await asked(db, make_user, live)
    await typed(user_id, phone, "yes")
    reply = await service.handle_command(
        NudgeContext(user_id, phone, "wamid.in.8", NOW),
        NudgeCommand(action="list", request="why did you remind me about that", target_text="Sarah"))
    assert "Follow up with Sarah Chen, due Mon Nov 2" in reply.text and "email you sent to Sarah Chen on Oct 29" in reply.text
    assert "I'll send the proposal by Monday." in reply.text and "you said yes" in reply.text


# ------------------------------------------------------------------- end to end

def kafka_body(event) -> dict:
    return {
        "id": event.id, "user_id": str(event.user_id), "source_type": event.source_type, "source_id": str(event.source_id),
        "content_location": event.content_location, "content_hash": event.content_hash, "created_at": NOW.isoformat(),
    }


@pytest.mark.parametrize("privacy,shown", [("detailed", "Follow up with Sarah Chen, due Mon Nov 2"), ("private", None)])
async def test_from_a_kafka_message_to_a_reminder_that_fires(db, make_user, live, monkeypatch, privacy, shown):
    from .commitment_helpers import add_sent
    user_id, phone = await make_user(privacy=privacy)
    live(phone)
    event = await add_sent(db, user_id)

    class Storage:
        async def get_text(self, location):
            assert location == event.content_location
            return event.content

    monkeypatch.setattr(event_log, "get_cold_storage", lambda: Storage())
    llm = FakeLlm(default=commitment_json())
    process = event_log.with_content(ingestion_consumer.build_handler(llm, "test-model", clock=lambda: NOW))
    await process(json.loads(json.dumps(kafka_body(event))))
    assert len(llm.calls) == 1 and (await only_row(db)).category == "commitment"      # sent mail went to the commitment reader only

    sender = FakeSender()
    await dl.run_once(sender, "w1", NOW)
    assert sender.calls[0][2].endswith('Say "stop suggesting promises" any time.') and "Sarah Chen" in sender.calls[0][2]

    assert (await typed(user_id, phone, "Yes", "wamid.in.1", NOW + timedelta(minutes=5))).text.startswith("Done.")
    fire_time = datetime(2026, 11, 1, 17, 0, 10, tzinfo=timezone.utc)
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).last_inbound_at = fire_time
    reminders = FakeSender()
    assert (await delivery.run_once(reminders, "w1", fire_time)).sent == 1
    body = reminders.calls[0][2]
    if shown:
        assert shown in body
    else:
        assert body == "You have a reminder from Wi. Tap Ask Wi to see it."
