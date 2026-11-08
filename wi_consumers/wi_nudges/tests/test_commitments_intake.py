"""Promises in sent mail: every gate, the stored row, duplicates, changes and
follow-ups. Mirror image of the deadline intake tests."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from wi_common.config import get_settings
from wi_common.db.models import (
    DeadlineIntakeStat, GoogleConnection, GoogleConnectionStatus, Nudge, NudgeOccurrence, NudgePreference, PendingAgentAction,
)
from wi_nudges.commitments import intake as cm
from wi_nudges.deadlines import intake as dl_intake
from wi_nudges.deadlines.detect import ExtractionError

from .commitment_helpers import EVIDENCE, NO_COMMITMENT, SARAH, add_sent, commitment_json, sent_text
from .deadline_helpers import FakeLlm, only_row, rows, update_row
from .helpers import NOW

pytestmark = pytest.mark.asyncio


@pytest.fixture
def live(monkeypatch):
    def turn_on(*phones, send=True):
        flags = get_settings().feature_flags
        monkeypatch.setattr(flags, "nudges_commitments_enabled", True)
        monkeypatch.setattr(flags, "nudges_commitments_phone_allowlist", ",".join(phones))
        monkeypatch.setattr(flags, "nudges_commitments_send_enabled", send)
    return turn_on


def llm(answer=None):
    return FakeLlm(default=answer if answer is not None else commitment_json())


async def run(event, fake, now=NOW):
    return await cm.handle(event, event.content, fake, "m", now)


async def stats(db):
    async with db.session() as session:
        return {r.outcome: r.count for r in (await session.execute(select(DeadlineIntakeStat))).scalars().all()}


# ------------------------------------------------------------------ the happy path

async def test_a_promise_in_sent_mail_becomes_one_pending_suggestion(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    event = await add_sent(db, user_id)
    fake = llm()
    assert await run(event, fake) == "stored"
    row = await only_row(db)
    assert (row.category, row.status, row.delivery_state, row.kind) == ("commitment", "PENDING", "NOT_SENT", "promise")
    assert row.due_date.isoformat() == "2026-11-02" and row.due_expression == "by Monday" and row.evidence == EVIDENCE
    assert row.counterparty_display == "Sarah Chen" and row.counterparty_address == "sarah@acme.com" and row.subject == "Proposal"
    assert row.action == "Follow up with Sarah Chen" and row.gmail_thread_id == "thread-1" and row.sensitive is False
    assert row.remind_at == datetime(2026, 11, 1, 17, 0, tzinfo=timezone.utc)        # Sunday 9:00 AM PST (DST ends that morning)
    assert row.sender_domain is None and row.sender_display is None                   # those mean "who sent mail I received"
    assert len(fake.calls) == 1 and "2026-10-29 (Thursday)" in fake.calls[0][1]


async def test_the_model_reads_what_the_user_wrote_and_never_a_forwarded_block(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    body = "I'll send the proposal by Monday.\n\n---------- Forwarded message ---------\nFrom: x\nsecret forwarded words"
    event = await add_sent(db, user_id, content=sent_text(body=body))
    fake = llm()
    await run(event, fake)
    assert "secret forwarded" not in fake.calls[0][1]


# ------------------------------------------------------------------------ gates

async def test_nothing_happens_unless_the_flag_is_on_and_the_phone_is_listed(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    event = await add_sent(db, user_id)
    fake = llm()
    assert await run(event, fake) == "flag_off"                                  # flag off
    live("+14155550000")
    assert await run(event, fake) == "flag_off"                                  # someone else's number is listed
    live()
    assert await run(event, fake) == "flag_off"                                  # EMPTY allowlist means nobody
    assert fake.calls == [] and await rows(db) == [] and await stats(db) == {}   # and nothing is even counted


async def test_not_opted_in_or_opted_out_users_are_skipped(db, make_user, live):
    user_id, phone = await make_user(opted_in=False)
    live(phone)
    event = await add_sent(db, user_id)
    assert await run(event, llm()) == "not_opted_in"
    async with db.session() as session:
        session.add(NudgePreference(user_id=user_id, timezone="America/Los_Angeles", opted_in_at=NOW, opted_out_at=NOW)) if False else None
    other, other_phone = await make_user()
    live(other_phone)
    async with db.session() as session:
        (await session.get(NudgePreference, other)).opted_out_at = NOW
    event = await add_sent(db, other)
    assert await run(event, llm()) == "not_opted_in"


async def test_inbox_mail_never_reaches_commitments_and_sent_mail_never_reaches_deadlines(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone)
    flags = get_settings().feature_flags
    monkeypatch.setattr(flags, "nudges_deadlines_enabled", True)
    monkeypatch.setattr(flags, "nudges_deadlines_phone_allowlist", phone)
    inbox = await add_sent(db, user_id, labels=("INBOX",))
    fake = llm()
    assert await run(inbox, fake) == "not_sent_mail" and fake.calls == []
    sent = await add_sent(db, user_id)
    assert await dl_intake.handle(sent, sent.content, fake, "m", NOW) == "from_self" and fake.calls == []


async def test_missing_labels_fall_back_to_the_from_address_being_the_users_own(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    mine = await add_sent(db, user_id, labels=())
    assert await run(mine, llm()) == "stored"
    theirs = await add_sent(db, user_id, labels=(), content=sent_text(frm="Sarah <sarah@acme.com>", to="Me <me@example.com>"))
    assert await run(theirs, llm()) == "not_sent_mail"


async def test_mail_only_to_yourself_is_not_a_promise_to_anyone(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    event = await add_sent(db, user_id, content=sent_text(to="Me <me@example.com>", body="Note to self: I'll send the proposal by Monday."))
    fake = llm()
    assert await run(event, fake) == "self_only" and fake.calls == []


async def test_a_cc_only_recipient_counts_and_is_named(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    event = await add_sent(db, user_id, content=sent_text(to="Me <me@example.com>", cc="Dana Lee <dana@acme.com>"))
    assert await run(event, llm(commitment_json(recipient_hint=None))) == "stored"
    assert (await only_row(db)).counterparty_display == "Dana Lee"


async def test_mail_from_before_the_feature_started_or_older_than_three_days_is_ignored(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    old = await add_sent(db, user_id, received=NOW - timedelta(days=4), discovery_started_at=NOW - timedelta(days=30))
    assert await run(old, llm()) == "too_old"
    backfill = await add_sent(db, user_id, received=NOW - timedelta(hours=3), discovery_started_at=NOW - timedelta(hours=1))
    assert await run(backfill, llm()) == "before_discovery"
    assert await rows(db) == []


async def test_a_document_that_is_not_the_users_or_changed_is_refused(db, make_user, live):
    user_id, phone = await make_user()
    other, _ = await make_user()
    live(phone)
    foreign = await add_sent(db, user_id, doc_user_id=other)
    assert await run(foreign, llm()) == "document_mismatch"
    changed = await add_sent(db, user_id, doc_hash="different")
    assert await run(changed, llm()) == "document_mismatch"


async def test_a_disconnected_or_missing_gmail_connection_is_refused(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    event = await add_sent(db, user_id)
    async with db.session() as session:
        connection = (await session.execute(select(GoogleConnection).where(GoogleConnection.user_id == user_id))).scalar_one()
        connection.status = GoogleConnectionStatus.DISCONNECTED
    assert await run(event, llm()) == "source_mismatch"


async def test_no_time_zone_means_no_model_call(db, make_user, live):
    user_id, phone = await make_user(tz=None)
    live(phone)
    event = await add_sent(db, user_id)
    fake = llm()
    assert await run(event, fake) == "no_timezone" and fake.calls == []


@pytest.mark.parametrize("body", [
    "Thanks for the call.", "Can you send me the file by Friday?", "We'll send it by Friday.", "I'll send the proposal.",
])
async def test_the_free_prefilter_stops_most_sent_mail_before_any_model_call(db, make_user, live, body):
    user_id, phone = await make_user()
    live(phone)
    event = await add_sent(db, user_id, content=sent_text(body=body))
    fake = llm()
    assert await run(event, fake) == "no_commitment_cue" and fake.calls == []


# ------------------------------------------------------------- model + validation

async def test_a_model_that_finds_nothing_is_counted_not_stored(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    event = await add_sent(db, user_id)
    assert await run(event, llm(NO_COMMITMENT)) == "no_commitment"
    assert await rows(db) == [] and (await stats(db)) == {"cm:no_commitment": 1}


@pytest.mark.parametrize("answer,outcome", [
    (commitment_json(promiser="other"), "rejected:not_my_promise"),
    (commitment_json(is_request=True), "rejected:request"),
    (commitment_json(is_conditional=True), "rejected:conditional"),
    (commitment_json(is_hedged=True), "rejected:hedged"),
    (commitment_json(already_done=True), "rejected:already_done"),
    (commitment_json(confidence="medium"), "rejected:low_confidence"),
    (commitment_json(evidence="I'll send the contract by Monday."), "rejected:evidence_not_found"),
    (commitment_json(due_expression="by Tuesday"), "rejected:bad_due_expression"),
    (commitment_json(due_date_guess="2026-11-09"), "rejected:date_disagreement"),
    (commitment_json(due_expression="by Monday", due_date_guess=None, evidence="I'll send the proposal by Monday."), "stored"),
])
async def test_a_rejected_promise_leaves_a_count_and_no_row(db, make_user, live, answer, outcome):
    user_id, phone = await make_user()
    live(phone)
    event = await add_sent(db, user_id)
    assert await run(event, llm(answer)) == outcome
    assert len(await rows(db)) == (1 if outcome == "stored" else 0)
    assert (await stats(db)).get(f"cm:{outcome}") == 1


async def test_two_different_promises_in_one_email_are_suppressed_not_picked_between(db, make_user, live):
    import json
    user_id, phone = await make_user()
    live(phone)
    body = "I'll send the proposal by Monday. I'll call you tomorrow."
    first = json.loads(commitment_json(evidence="I'll send the proposal by Monday."))["commitments"][0]
    second = json.loads(commitment_json(evidence="I'll call you tomorrow.", due_expression="tomorrow", due_date_guess="2026-10-30"))["commitments"][0]
    event = await add_sent(db, user_id, content=sent_text(body=body))
    assert await run(event, llm(json.dumps({"commitments": [first, second]}))) == "rejected:multiple_commitments"
    assert await rows(db) == []


@pytest.mark.parametrize("kind", ["timeout", "provider", "malformed", "config"])
async def test_a_model_failure_raises_and_is_counted_never_no_commitment(db, make_user, live, kind):
    user_id, phone = await make_user()
    live(phone)
    event = await add_sent(db, user_id)
    with pytest.raises(ExtractionError):
        await run(event, FakeLlm(ExtractionError(kind, "x")))
    assert (await stats(db)) == {f"cm:extract_failed:{kind}": 1} and await rows(db) == []
    assert await run(event, llm()) == "stored"                                    # and the retry works


async def test_a_malformed_reply_is_a_retried_failure(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    event = await add_sent(db, user_id)
    with pytest.raises(ExtractionError):
        await run(event, FakeLlm(default="I think there is a promise on Monday."))
    assert await rows(db) == []


# ----------------------------------------------------------------- who and when

async def test_the_person_comes_from_the_header_never_from_the_model(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    to = f"{SARAH}, Bob Ray <bob@acme.com>"
    hallucinated = await add_sent(db, user_id, content=sent_text(to=to), thread_id="a")
    await run(hallucinated, llm(commitment_json(recipient_hint="Priya")))
    named = await add_sent(db, user_id, content=sent_text(to=to), thread_id="b")
    await run(named, llm(commitment_json(recipient_hint="bob")))
    first, second = await rows(db)
    assert first.counterparty_display is None and first.action == 'Follow up on "Proposal"'      # unclear: the subject, no guess
    assert second.counterparty_display == "Bob Ray" and second.counterparty_address == "bob@acme.com"


async def test_the_sent_day_is_the_users_local_day_not_utc(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    sent_at = datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc)                # Saturday Oct 31, 11:30 PM Pacific
    event = await add_sent(db, user_id, received=sent_at, content=sent_text(body="I'll send it tomorrow."))
    answer = commitment_json(evidence="I'll send it tomorrow.", due_expression="tomorrow", due_date_guess="2026-11-01")
    outcome = await cm.handle(event, event.content, llm(answer), "m", sent_at + timedelta(minutes=5))
    row = await only_row(db)
    assert row.due_date.isoformat() == "2026-11-01"                              # local "tomorrow" (UTC would say Nov 2)
    assert outcome == "no_time_left" and row.status == "EXPIRED"                 # 11:35 PM: too late for an evening reminder


async def test_a_promise_due_today_is_stored_expired_and_never_asked(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    event = await add_sent(db, user_id, content=sent_text(body="I'll send it today."))
    answer = commitment_json(evidence="I'll send it today.", due_expression="today", due_date_guess="2026-10-29")
    assert await run(event, llm(answer)) == "no_time_left"
    row = await only_row(db)
    assert (row.status, row.last_error_code) == ("EXPIRED", "no_time_left")


async def test_a_period_phrase_is_stored_with_its_assumption(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    event = await add_sent(db, user_id, content=sent_text(body="I will review the material and share my thoughts this week."))
    answer = commitment_json(
        evidence="I will review the material and share my thoughts this week.", due_expression="this week", due_date_guess=None)
    assert await run(event, llm(answer)) == "stored"
    row = await only_row(db)
    assert row.due_date.isoformat() == "2026-10-30" and row.date_assumption == "this week" and row.due_expression == "this week"


async def test_money_or_health_text_is_marked_sensitive(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    body = "I'll send the invoice by Monday."
    event = await add_sent(db, user_id, content=sent_text(body=body))
    await run(event, llm(commitment_json(evidence=body)))
    assert (await only_row(db)).sensitive is True


# ------------------------------------------------- duplicates, changes, follow-ups

async def stored(db, user_id, thread="thread-1", answer=None, body=None, now=NOW, **kw):
    event = await add_sent(db, user_id, thread_id=thread, content=sent_text(body=body) if body else None, **kw)
    return await run(event, llm(answer), now), event


async def test_the_same_message_twice_is_one_suggestion(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    event = await add_sent(db, user_id)
    assert await run(event, llm()) == "stored"
    assert await run(event, llm()) == "duplicate_event" and len(await rows(db)) == 1


async def test_the_same_promise_restated_after_it_was_asked_is_suppressed(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await stored(db, user_id)
    await update_row(db, (await only_row(db)).id, status="OPEN", delivery_state="SENT")
    outcome, _ = await stored(db, user_id)
    assert outcome == "same_commitment"
    assert [(r.status, r.suppressed_reason) for r in await rows(db)] == [("OPEN", None), ("SUPPRESSED", "same_commitment")]


async def test_a_restated_promise_before_it_was_asked_leaves_exactly_one_live_suggestion(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await stored(db, user_id)
    outcome, _ = await stored(db, user_id)                  # the newer message is a follow-up AND the same promise
    assert outcome == "stored"
    assert [(r.status, r.suppressed_reason) for r in await rows(db)] == [("SUPPRESSED", "followed_up"), ("PENDING", None)]


async def test_a_changed_date_replaces_an_unasked_suggestion(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await stored(db, user_id)
    body = "Sorry, I'll send it Tuesday instead."
    outcome, _ = await stored(db, user_id, body=body, answer=commitment_json(
        evidence=body, due_expression="Tuesday", due_date_guess="2026-11-03"))
    assert outcome == "stored"
    old, new = await rows(db)
    assert old.status == "SUPPRESSED"                                        # withdrawn (the later message also counts as a follow-up)
    assert (new.status, new.due_date.isoformat()) == ("PENDING", "2026-11-03")


async def test_a_changed_date_also_withdraws_a_question_already_asked(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await stored(db, user_id)
    old = await only_row(db)
    async with db.session() as session:
        pending = PendingAgentAction(user_id=user_id, kind="nudge_deadline_suggestion", payload={"suggestion_id": str(old.id)},
                                     status="PENDING", expires_at=NOW + timedelta(hours=20))
        session.add(pending)
        await session.flush()
        pending_id = pending.id
    await update_row(db, old.id, status="OPEN", delivery_state="SENT", pending_action_id=pending_id, expires_at=NOW + timedelta(hours=20))
    body = "Sorry, I'll send it Tuesday instead."
    await stored(db, user_id, body=body, answer=commitment_json(evidence=body, due_expression="Tuesday", due_date_guess="2026-11-03"))
    async with db.session() as session:
        assert (await session.get(PendingAgentAction, pending_id)).status.value == "CANCELLED"     # a late yes finds it withdrawn
    assert (await rows(db))[0].status == "SUPPRESSED"


async def test_after_acceptance_a_later_changed_date_is_counted_and_the_reminder_left_alone(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await stored(db, user_id)
    await update_row(db, (await only_row(db)).id, status="ACCEPTED")
    body = "Sorry, I'll send it Tuesday instead."
    outcome, _ = await stored(db, user_id, body=body, answer=commitment_json(evidence=body, due_expression="Tuesday", due_date_guess="2026-11-03"))
    assert outcome == "possible_source_update"
    assert [r.status for r in await rows(db)] == ["ACCEPTED", "SUPPRESSED"]


async def test_a_declined_promise_is_never_offered_again_even_with_a_new_date(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await stored(db, user_id)
    await update_row(db, (await only_row(db)).id, status="DECLINED")
    body = "I'll send it Tuesday."
    outcome, _ = await stored(db, user_id, body=body, answer=commitment_json(evidence=body, due_expression="Tuesday", due_date_guess="2026-11-03"))
    assert outcome == "declined_before"


async def test_another_thread_with_the_same_person_and_day_is_a_separate_promise(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await stored(db, user_id, thread="t1")
    outcome, _ = await stored(db, user_id, thread="t2")
    assert outcome == "stored" and len(await rows(db)) == 2


async def test_a_followup_message_withdraws_an_unasked_suggestion_only(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await stored(db, user_id, thread="t1")
    await stored(db, user_id, thread="t2")
    asked_row = (await rows(db))[1]
    await update_row(db, asked_row.id, status="OPEN", delivery_state="SENT")
    for thread in ("t1", "t2"):                                                 # a follow-up with no promise cue, to the same person
        follow = await add_sent(db, user_id, thread_id=thread, content=sent_text(body="Attached, as discussed."))
        fake = llm()
        assert await run(follow, fake) == "no_commitment_cue" and fake.calls == []
    first, second = await rows(db)
    assert (first.status, first.suppressed_reason) == ("SUPPRESSED", "followed_up")
    assert second.status == "OPEN"                                              # already asked: left to the user's answer


async def test_a_followup_to_someone_else_in_the_thread_changes_nothing(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await stored(db, user_id)
    other = await add_sent(db, user_id, content=sent_text(to="Bob Ray <bob@acme.com>", body="FYI."))
    await run(other, llm())
    assert (await only_row(db)).status == "PENDING"


async def test_an_existing_reminder_for_the_same_person_and_day_means_no_suggestion(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    async with db.session() as session:
        nudge = Nudge(user_id=user_id, title="Send Sarah the proposal", kind="todo", tz="America/Los_Angeles", state="ACTIVE", series_version=1, source="typed")
        session.add(nudge)
        await session.flush()
        session.add(NudgeOccurrence(nudge_id=nudge.id, user_id=user_id, due_at=datetime(2026, 11, 1, 16, 0, tzinfo=timezone.utc),
                                    due_local=datetime(2026, 11, 1, 9, 0), state="SCHEDULED"))
    outcome, _ = await stored(db, user_id)
    assert outcome == "already_tracked"
    assert (await only_row(db)).suppressed_reason == "already_tracked"


async def test_a_user_who_said_stop_suggesting_promises_is_not_read_at_all(db, make_user, live):
    from wi_nudges.commitments import store as commit_store
    user_id, phone = await make_user()
    live(phone)
    async with db.session() as session:
        await commit_store.set_suppressed(session, user_id, "commitment", True, NOW)
    event = await add_sent(db, user_id)
    fake = llm()
    assert await run(event, fake) == "suppressed_category" and fake.calls == [] and await rows(db) == []


async def test_logs_carry_ids_and_outcomes_but_never_names_subjects_or_quotes(db, make_user, live, caplog):
    import logging
    user_id, phone = await make_user()
    live(phone)
    event = await add_sent(db, user_id, content=sent_text(subject="Secret merger"))
    with caplog.at_level(logging.DEBUG):
        await run(event, llm())
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "Sarah" not in text and "Secret merger" not in text and "proposal" not in text.lower()
