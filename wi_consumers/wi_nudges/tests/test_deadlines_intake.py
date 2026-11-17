"""From a document-ready event to a stored suggestion: every gate, the
duplicate rules, and what is (and is not) written."""
import asyncio
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from wi_common.config import get_settings
from wi_common.db.models import GoogleConnection, IngestionDocument, NudgePreference
from wi_nudges import ingestion_consumer
from wi_nudges.deadlines import intake

from sqlalchemy import select

from wi_common.db.models import DeadlineIntakeStat
from wi_nudges.deadlines import detect

from .deadline_helpers import (
    BODY, EVIDENCE, NO_DEADLINE, FakeLlm, add_email, bill, deadline_json, email_text, only_row, rows, update_row,
)
from .helpers import NOW

pytestmark = pytest.mark.asyncio


@pytest.fixture
def deadlines_on(monkeypatch):
    def turn_on(phone, send=False):
        flags = get_settings().feature_flags
        monkeypatch.setattr(flags, "nudges_deadlines_enabled", True)
        monkeypatch.setattr(flags, "nudges_allowlist", phone)
        monkeypatch.setattr(flags, "nudges_deadlines_send_enabled", send)
    return turn_on


async def run(event, llm, now=NOW):
    return await intake.handle(event, event.content, llm, "test-model", now)


async def setup(db, make_user, deadlines_on, **user_kw):
    user_id, phone = await make_user(**user_kw)
    deadlines_on(phone)
    return user_id, phone


# -------------------------------------------------------------- happy path

async def test_a_bill_email_becomes_one_pending_suggestion_with_full_provenance(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id)
    llm = FakeLlm()
    assert await run(event, llm) == "stored"
    row = await only_row(db)
    assert (row.status, row.delivery_state, row.suppressed_reason) == ("PENDING", "NOT_SENT", None)
    assert (row.user_id, row.source_type, row.source_id) == (user_id, "GMAIL_MESSAGE", event.source_id)
    assert (row.gmail_thread_id, row.content_hash) == ("thread-1", event.content_hash)
    assert row.email_received_at == NOW - timedelta(hours=2)
    assert (row.sender_domain, row.sender_display) == ("acme-electric.com", "Acme Electric")
    assert (row.kind, row.action, row.amount_text, row.amount_norm, row.account_ref) == (
        "payment", "Payment to Acme Electric", "$84.20", "USD 84.20", None)
    assert row.due_date == date(2026, 11, 14) and row.evidence == EVIDENCE and row.tz == "America/Los_Angeles"
    assert row.remind_at == datetime(2026, 11, 13, 17, 0, tzinfo=timezone.utc)        # 9:00 AM Pacific
    assert (row.extractor_version, row.model_name, row.confidence) == ("dl4", "test-model", "high")
    assert row.deadline_key and len(row.deadline_key) == 40
    assert (row.pending_action_id, row.nudge_id, row.wamid, row.attempt_count) == (None, None, None, 0)
    assert len(llm.calls) == 1 and "Email date: 2026-10-29" in llm.calls[0][1]


async def test_payment_dues_wording_reaches_the_model_and_is_stored(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    evidence = "Payment dues for $1 on Nov 16th 2026"
    event = await add_email(db, user_id, content=email_text(body=evidence + "."))
    answer = deadline_json(amount="$1", due_date="2026-11-16", evidence=evidence)

    assert await run(event, FakeLlm(answer)) == "stored"
    row = await only_row(db)
    assert row.due_date == date(2026, 11, 16)
    assert row.amount_norm == "USD 1.00"


async def test_the_model_is_given_the_email_text_but_nothing_is_stored_from_it(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id)
    llm = FakeLlm()
    await run(event, llm)
    assert "Acme Electric" in llm.calls[0][1]
    row = await only_row(db)
    stored = " ".join(str(v) for v in vars(row).values() if isinstance(v, str))
    assert BODY not in stored and "Pay online to avoid" not in stored       # only the short quote is kept


# --------------------------------------------------------------------- gates

async def test_a_calendar_event_is_not_for_deadlines(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id, source_type="CALENDAR_EVENT")
    llm = FakeLlm()
    assert await run(event, llm) == "not_gmail" and llm.calls == [] and await rows(db) == []


async def test_mail_received_before_discovery_started_is_backfill_not_a_suggestion(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    received = NOW - timedelta(hours=2)
    event = await add_email(db, user_id, received=received, discovery_started_at=NOW - timedelta(hours=1))
    llm = FakeLlm()
    assert await run(event, llm) == "before_discovery"
    assert llm.calls == [] and await rows(db) == []


async def test_a_connection_that_predates_the_boundary_counts_mail_received_after_it_was_connected(db, make_user, deadlines_on):
    """Every connection that existed at rollout has no recorded boundary: without a fallback
    the feature would silently never fire for them."""
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id, watch_registered=False)           # connected a day before the mail arrived
    assert await run(event, FakeLlm()) == "stored"


async def test_a_connection_that_predates_the_boundary_still_rejects_the_initial_backfill(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    received = NOW - timedelta(days=2)
    event = await add_email(db, user_id, watch_registered=False, received=received, connected_at=NOW - timedelta(hours=1))
    llm = FakeLlm()
    assert await run(event, llm) == "before_discovery"                       # arrived before the account was connected
    assert llm.calls == [] and await rows(db) == []


async def test_an_ambiguous_source_connection_is_never_treated_as_live(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id)
    async with db.session() as session:
        from wi_common.db.models import GoogleConnection, IngestionDocument
        from sqlalchemy import select
        doc = (await session.execute(select(IngestionDocument).where(IngestionDocument.source_id == event.source_id))).scalar_one()
        doc.doc_metadata = {k: v for k, v in doc.doc_metadata.items() if k != "connection_id"}
        doc.doc_metadata = {**doc.doc_metadata, "recipients": "someone-else@example.com"}
        first = (await session.execute(select(GoogleConnection).where(GoogleConnection.user_id == user_id))).scalars().first()
        session.add(GoogleConnection(
            user_id=user_id, google_subject_id="other", google_email="second@example.com", encrypted_refresh_token="x",
            granted_scopes=[], status=first.status, connected_at=first.connected_at,
        ))
    assert await run(event, FakeLlm()) == "before_discovery"


async def test_nothing_happens_while_the_deadlines_flag_is_off(db, make_user, monkeypatch):
    user_id, _ = await make_user()
    event = await add_email(db, user_id)
    llm = FakeLlm()
    assert await run(event, llm) == "flag_off" and llm.calls == [] and await rows(db) == []


async def test_an_empty_allowlist_means_nobody_not_everybody(db, make_user, monkeypatch):
    user_id, _ = await make_user()
    flags = get_settings().feature_flags
    monkeypatch.setattr(flags, "nudges_deadlines_enabled", True)
    monkeypatch.setattr(flags, "nudges_allowlist", "")
    assert await run(await add_email(db, user_id), FakeLlm()) == "flag_off"


async def test_a_number_not_on_the_allowlist_is_ignored(db, make_user, deadlines_on):
    user_id, _ = await make_user()
    deadlines_on("+19998887777")
    llm = FakeLlm()
    assert await run(await add_email(db, user_id), llm) == "flag_off" and llm.calls == []


async def test_the_allowlist_matches_digits_whatever_the_formatting(db, make_user, deadlines_on):
    user_id, phone = await make_user(phone="+14155550123")
    deadlines_on("1 (415) 555-0123, +19998887777")
    assert await run(await add_email(db, user_id), FakeLlm()) == "stored"


async def test_the_nudges_plumbing_switch_must_also_be_on(db, make_user, deadlines_on, monkeypatch):
    user_id, _ = await setup(db, make_user, deadlines_on)
    monkeypatch.setattr(get_settings().feature_flags, "nudges_plumbing_enabled", False)
    assert await run(await add_email(db, user_id), FakeLlm()) == "flag_off"


async def test_a_user_with_no_reminder_preferences_has_not_opted_in(db, make_user, deadlines_on, explicit_opt_in):
    user_id, _ = await setup(db, make_user, deadlines_on, tz=None, opted_in=False, window_open=False)
    llm = FakeLlm()
    assert await run(await add_email(db, user_id), llm) == "not_opted_in" and llm.calls == [] and await rows(db) == []


async def test_a_user_who_never_opted_in_is_skipped_even_with_a_timezone(db, make_user, deadlines_on, explicit_opt_in):
    user_id, _ = await setup(db, make_user, deadlines_on, opted_in=False)
    assert await run(await add_email(db, user_id), FakeLlm()) == "not_opted_in"


async def test_reminders_are_on_by_default_without_an_opt_in(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on, opted_in=False)
    assert await run(await add_email(db, user_id), FakeLlm()) == "stored"


async def test_a_user_with_no_preferences_row_is_on_by_default_and_zoned_by_phone(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on, phone="+918307952536", tz=None, opted_in=False, window_open=False)
    assert await run(await add_email(db, user_id), FakeLlm()) == "stored"
    assert (await only_row(db)).tz == "Asia/Kolkata"


async def test_a_phone_in_a_multi_zone_country_still_needs_a_timezone(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on, tz=None, opted_in=False)      # +1 number
    llm = FakeLlm()
    assert await run(await add_email(db, user_id), llm) == "no_timezone" and llm.calls == []


async def test_a_stored_timezone_beats_the_phone(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on, phone="+918307952536", tz="Europe/London")
    assert await run(await add_email(db, user_id), FakeLlm()) == "stored"
    assert (await only_row(db)).tz == "Europe/London"


async def test_a_user_who_turned_reminders_off_is_skipped(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).opted_out_at = NOW
    llm = FakeLlm()
    assert await run(await add_email(db, user_id), llm) == "not_opted_in" and llm.calls == []


async def test_an_event_with_no_stored_document_is_dropped(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id)
    async with db.session() as session:
        await session.delete(await session.get(IngestionDocument, (await session.execute(
            IngestionDocument.__table__.select().where(IngestionDocument.source_id == event.source_id))).first().id))
    assert await run(event, FakeLlm()) == "no_document"


async def test_a_document_belonging_to_another_user_is_never_read(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    other_id, _ = await make_user()
    event = await add_email(db, user_id, doc_user_id=other_id)
    llm = FakeLlm()
    assert await run(event, llm) == "document_mismatch" and llm.calls == [] and await rows(db) == []


async def test_a_document_whose_content_hash_differs_from_the_event_is_skipped(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id, doc_hash="a-newer-version")
    llm = FakeLlm()
    assert await run(event, llm) == "document_mismatch" and llm.calls == []


async def test_sender_and_labels_come_from_the_event_when_the_row_keeps_only_ids(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id, labels=("SENT",))
    async with db.session() as session:          # what wi_connectors now stores: ids only
        doc = (await session.execute(select(IngestionDocument).where(IngestionDocument.source_id == event.source_id))).scalar_one()
        event.metadata = {k: v for k, v in doc.doc_metadata.items() if k in ("sender", "labels", "recipients")}
        doc.doc_metadata = {k: v for k, v in doc.doc_metadata.items() if k not in event.metadata}
    llm = FakeLlm()
    assert await run(event, llm) == "from_self" and llm.calls == []


async def test_mail_the_user_sent_is_skipped_by_the_sent_label(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    llm = FakeLlm()
    assert await run(await add_email(db, user_id, labels=("SENT",)), llm) == "from_self" and llm.calls == []


async def add_connection(db, user_id, email):
    async with db.session() as session:
        session.add(GoogleConnection(
            id=uuid.uuid4(), user_id=user_id, google_subject_id=uuid.uuid4().hex, google_email=email,
            encrypted_refresh_token="x", granted_scopes=[],
        ))


async def test_without_labels_a_sender_that_is_a_connected_address_means_sent_by_the_user(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    await add_connection(db, user_id, "me@example.com")
    event = await add_email(db, user_id, labels=(), sender="Me <ME@example.com>")
    assert await run(event, FakeLlm()) == "from_self"


async def test_mail_sent_from_one_connected_account_to_another_is_read_in_the_receiving_mailbox(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    await add_connection(db, user_id, "work@example.com")
    await add_connection(db, user_id, "home@example.com")
    # the copy in the sending mailbox carries SENT, the copy in the receiving mailbox carries INBOX
    sent_copy = await add_email(db, user_id, labels=("SENT",), sender="work@example.com", thread_id="t-note")
    inbox_copy = await add_email(db, user_id, labels=("INBOX",), sender="work@example.com", thread_id="t-note")
    llm = FakeLlm()
    assert await run(sent_copy, llm) == "from_self"
    assert await run(inbox_copy, llm) == "stored"


async def test_the_same_email_in_two_connected_accounts_is_asked_about_once(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    first = await add_email(db, user_id, thread_id="t-a")
    second = await add_email(db, user_id, thread_id="t-b")       # same bill, the other mailbox's copy
    llm = FakeLlm()
    assert await run(first, llm) == "stored"
    assert await run(second, llm) == "same_deadline"
    assert [r.status for r in await rows(db)] == ["PENDING", "SUPPRESSED"]


@pytest.mark.parametrize("age_days,outcome", [(6, "stored"), (8, "too_old")])
async def test_only_recent_email_is_considered(db, make_user, deadlines_on, age_days, outcome):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id, received=NOW - timedelta(days=age_days))
    # An older email is judged against its own date: state the deadline relative to it.
    assert await run(event, FakeLlm()) == outcome


async def test_ordinary_mail_never_reaches_the_model(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    llm = FakeLlm()
    newsletter = await add_email(db, user_id, content=email_text(body="Top stories of November 14, 2026. Read more online."))
    chat = await add_email(db, user_id, content=email_text(body="Lunch tomorrow? Pay you back later."))
    assert await run(newsletter, llm) == "no_keywords" and await run(chat, llm) == "no_keywords"
    assert llm.calls == [] and await rows(db) == []


async def test_no_timezone_means_no_model_call(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on, tz=None)
    llm = FakeLlm()
    assert await run(await add_email(db, user_id), llm) == "no_timezone" and llm.calls == []


async def test_the_calendars_timezone_is_used_when_none_is_stored(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on, tz=None)
    async with db.session() as session:
        session.add(IngestionDocument(
            id=uuid.uuid4(), user_id=user_id, source_type="CALENDAR_EVENT", source_id=uuid.uuid4(), content_hash="c",
            doc_metadata={"timezone": "Europe/London"},
        ))
    assert await run(await add_email(db, user_id), FakeLlm()) == "stored"
    assert (await only_row(db)).tz == "Europe/London"


# ----------------------------------------------------------- what the model says

async def test_no_deadline_stores_nothing(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    assert await run(await add_email(db, user_id), FakeLlm(NO_DEADLINE)) == "no_deadline" and await rows(db) == []


async def funnel(db):
    async with db.session() as session:
        return {o: c for o, c in (await session.execute(select(DeadlineIntakeStat.outcome, DeadlineIntakeStat.count))).all()}


@pytest.mark.parametrize("garbage", [
    "I could not find anything", "{not json", "", "[1, 2]", '{"deadline": "soon"}', '{"nothing": 1}',
    # right shape, wrong types: a string where a bool belongs must not be truthy-coerced
    deadline_json(already_handled="false"), deadline_json(already_handled="no"), deadline_json(due_date=20261114),
    deadline_json(confidence=["high"]), deadline_json(evidence=None),
])
async def test_an_unreadable_answer_is_an_extraction_failure_never_no_deadline(db, make_user, deadlines_on, garbage):
    user_id, _ = await setup(db, make_user, deadlines_on)
    with pytest.raises(detect.ExtractionError) as failure:
        await run(await add_email(db, user_id), FakeLlm(garbage))
    assert failure.value.kind == "malformed" and await rows(db) == []
    assert await funnel(db) == {"extract_failed:malformed": 1}


async def test_an_explicit_null_is_the_only_way_to_say_there_is_no_deadline(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    assert await run(await add_email(db, user_id), FakeLlm('{"deadline": null}')) == "no_deadline"
    assert await run(await add_email(db, user_id), FakeLlm('```json\n{"deadline": null}\n```')) == "no_deadline"
    assert await funnel(db) == {"no_deadline": 2}


async def test_a_reply_wrapped_in_prose_is_still_read_when_it_holds_the_json(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    assert await run(await add_email(db, user_id), FakeLlm("Here you go:\n" + deadline_json())) == "stored"


async def test_an_autopay_or_already_paid_email_is_dropped(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    assert await run(await add_email(db, user_id), FakeLlm(deadline_json(already_handled=True))) == "already_handled"
    assert await rows(db) == []


@pytest.mark.parametrize("override,reason", [
    ({"evidence": "Your payment of $84.20 is due by November 20, 2026"}, "evidence_not_found"),   # not in the email
    ({"due_date": "2026-11-15"}, "date_not_in_quote"),                                            # quote says the 14th
    ({"due_date": "next friday"}, "bad_date"),
    ({"due_date": "2027-11-14", "evidence": EVIDENCE}, "date_not_in_quote"),
    ({"evidence": ""}, "bad_evidence"),
    ({"evidence": "x" * 301}, "bad_evidence"),
    ({"amount": "$999,999.99"}, "amount_not_in_email"),
    ({"amount": "lots"}, "amount_not_in_email"),
    ({"account_ref": "ending 6666"}, "account_not_in_email"),
    ({"account_ref": "no-digits-here"}, "account_not_in_email"),
])
async def test_a_model_answer_the_code_cannot_verify_is_dropped(db, make_user, deadlines_on, override, reason):
    user_id, _ = await setup(db, make_user, deadlines_on)
    assert await run(await add_email(db, user_id), FakeLlm(deadline_json(**override))) == f"rejected:{reason}"
    assert await rows(db) == []


async def test_a_date_far_in_the_future_is_out_of_range(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    body = "Your policy renewal is due by November 14, 2027."
    event = await add_email(db, user_id, content=email_text(body=body))
    answer = deadline_json(due_date="2027-11-14", evidence="Your policy renewal is due by November 14, 2027")
    assert await run(event, FakeLlm(answer)) == "rejected:out_of_range"


async def test_an_ambiguous_numeric_date_is_dropped(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id, content=email_text(body="Payment is due 03/04/2026 at the latest."))
    answer = deadline_json(due_date="2026-04-03", evidence="Payment is due 03/04/2026 at the latest")
    assert await run(event, FakeLlm(answer)) == "review:ambiguous_date"


async def test_a_quote_may_differ_from_the_email_in_case_and_spacing(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id)
    answer = deadline_json(evidence="your  payment of $84.20\nis DUE by November 14, 2026")
    assert await run(event, FakeLlm(answer)) == "stored"


async def test_the_date_may_be_written_numerically_while_the_model_returns_iso(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id, content=email_text(body="Amount due $84.20. Pay by 11/14/2026 online."))
    assert await run(event, FakeLlm(deadline_json(evidence="Pay by 11/14/2026 online"))) == "stored"


async def test_only_high_confidence_becomes_a_pending_suggestion(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    assert await run(await add_email(db, user_id), FakeLlm(deadline_json(confidence="medium"))) == "low_confidence"
    row = await only_row(db)
    assert (row.status, row.suppressed_reason, row.confidence) == ("SUPPRESSED", "low_confidence", "medium")


async def test_an_unknown_confidence_value_is_treated_as_low(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    await run(await add_email(db, user_id), FakeLlm(deadline_json(confidence="certain")))
    assert (await only_row(db)).confidence == "low"


async def test_a_low_confidence_row_does_not_block_a_later_confident_email(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    llm = FakeLlm(deadline_json(confidence="medium"), deadline_json())
    assert await run(await add_email(db, user_id, thread_id="t1"), llm) == "low_confidence"
    assert await run(await add_email(db, user_id, thread_id="t2"), llm) == "stored"
    assert [r.status for r in await rows(db)] == ["SUPPRESSED", "PENDING"]


async def test_a_deadline_with_no_time_left_is_recorded_but_never_asked(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    late = datetime(2026, 11, 3, 6, 0, tzinfo=timezone.utc)                   # 10 PM Pacific on Nov 2, due tomorrow
    body = "Your payment of $84.20 is due by November 3, 2026."
    event = await add_email(db, user_id, content=email_text(body=body), received=late - timedelta(hours=1))
    answer = deadline_json(due_date="2026-11-03", evidence="Your payment of $84.20 is due by November 3, 2026")
    assert await run(event, FakeLlm(answer), now=late) == "no_time_left"
    row = await only_row(db)
    assert (row.status, row.delivery_state, row.last_error_code) == ("EXPIRED", "NOT_SENT", "no_time_left")


async def test_a_deadline_due_today_is_asked_about_for_this_evening(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    now = datetime(2026, 11, 14, 17, 0, tzinfo=timezone.utc)                   # the 14th, 9 AM Pacific
    event = await add_email(db, user_id, received=now - timedelta(hours=1))
    assert await run(event, FakeLlm(), now=now) == "stored"
    row = await only_row(db)
    assert (row.status, row.kind) == ("PENDING", "today")
    assert row.remind_at == datetime(2026, 11, 15, 2, 0, tzinfo=timezone.utc)   # 6:00 PM Pacific the same day


async def test_a_deadline_due_today_with_no_evening_left_gets_no_suggestion(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    now = datetime(2026, 11, 15, 5, 0, tzinfo=timezone.utc)                    # the 14th, 9 PM Pacific
    event = await add_email(db, user_id, received=now - timedelta(hours=1))
    assert await run(event, FakeLlm(), now=now) == "no_time_left"
    assert (await only_row(db)).status == "EXPIRED"


async def test_the_model_call_is_bounded_and_a_timeout_raises_so_the_consumer_retries(db, make_user, deadlines_on, monkeypatch):
    from wi_nudges.config import get_config

    user_id, _ = await setup(db, make_user, deadlines_on)
    monkeypatch.setattr(get_config(), "deadline_extractor_timeout_seconds", 0.05)

    async def never(system, user):
        await asyncio.sleep(5)

    event = await add_email(db, user_id)
    started = asyncio.get_event_loop().time()
    with pytest.raises(detect.ExtractionError) as failure:
        await intake.handle(event, event.content, never, "m", NOW)
    assert failure.value.kind == "timeout" and asyncio.get_event_loop().time() - started < 1 and await rows(db) == []
    assert await funnel(db) == {"extract_failed:timeout": 1}


async def test_a_failing_model_call_raises_and_stores_nothing(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id)
    with pytest.raises(detect.ExtractionError) as failure:
        await run(event, FakeLlm(RuntimeError("credential rejected")))
    assert failure.value.kind == "provider" and await rows(db) == []
    assert await funnel(db) == {"extract_failed:provider": 1}


async def test_a_configuration_error_from_the_model_wrapper_is_counted_and_raised(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    with pytest.raises(detect.ExtractionError) as failure:
        await run(await add_email(db, user_id), FakeLlm(detect.ExtractionError("config", "LLM_MODEL is not set")))
    assert failure.value.kind == "config" and await funnel(db) == {"extract_failed:config": 1}


# ------------------------------------------------- what the model may not invent

async def test_a_fabricated_amount_and_account_cannot_reach_a_reminder(db, make_user, deadlines_on):
    """The due date and quote are real, but the amount and account were made up."""
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id, content=email_text(body="Your Acme payment is due November 14, 2026."))
    evil = deadline_json(
        amount="$999,999.99", account_ref="ending 6666", evidence="Your Acme payment is due November 14, 2026",
        action="Wire Evil Corp secret account",
    )
    assert await run(event, FakeLlm(evil)) == "rejected:amount_not_in_email"
    assert await rows(db) == []


async def test_a_grounded_amount_and_account_are_kept_and_the_model_text_is_ignored(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    content, answer = bill(amount="$84.20", account="ending 4417")
    answer = deadline_json(**{**__import__("json").loads(answer)["deadline"], "action": "Wire Evil Corp secret account"})
    assert await run(await add_email(db, user_id, content=content), FakeLlm(answer)) == "stored"
    row = await only_row(db)
    assert (row.amount_text, row.amount_norm, row.account_ref) == ("$84.20", "USD 84.20", "4417")
    assert row.action == "Payment to Acme Electric" and "Evil" not in " ".join(str(v) for v in vars(row).values())


@pytest.mark.parametrize("amount", ["$84.20", "84.20 USD", "USD 84.20", "$84.2"])
async def test_the_amount_may_be_written_differently_in_the_email_than_the_model_gives_it(db, make_user, deadlines_on, amount):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id, content=email_text(body="Amount due 84.20 USD. Your payment is due by November 14, 2026."))
    answer = deadline_json(amount=amount, evidence="Your payment is due by November 14, 2026")
    assert await run(event, FakeLlm(answer)) == "stored"


async def test_a_null_amount_and_account_are_fine(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id, content=email_text(body="Your payment is due by November 14, 2026."))
    assert await run(event, FakeLlm(deadline_json(amount=None, evidence="Your payment is due by November 14, 2026"))) == "stored"


# ------------------------------------------------------------- long emails

def long_email(pad=9000, tail="Your payment of $84.20 is due by November 14, 2026."):
    return email_text(body=("Thanks for being a customer. " * (pad // 29)) + "\n\n" + tail + "\n\nSee you soon.")


async def test_a_deadline_deep_in_a_long_email_still_reaches_the_model(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    content = long_email()
    assert len(content) > 9000
    event = await add_email(db, user_id, content=content)
    llm = FakeLlm()
    assert await run(event, llm) == "stored"
    prompt = llm.calls[0][1]
    assert EVIDENCE in prompt and len(prompt) < 7000 and "Subject: Your November bill is ready" in prompt


def test_the_excerpt_keeps_the_header_and_the_windows_around_dates_and_stays_within_the_limit():
    content = long_email(20000)
    shown = detect.excerpt(content)
    assert len(shown) <= detect.MAX_PROMPT_CHARS and shown.startswith("Subject:") and EVIDENCE in shown
    assert detect.excerpt("short email") == "short email"


def test_the_excerpt_prefers_dates_near_a_deadline_word_over_other_dates():
    filler = "Nothing to see here. " * 400
    body = f"Posted on March 3, 2026. {filler} Your payment is due by November 14, 2026. {filler} Meeting was on May 5, 2026. {filler * 3}"
    shown = detect.excerpt(email_text(body=body), limit=1500)
    assert "due by November 14, 2026" in shown


def test_a_long_email_with_no_dates_is_cut_to_the_limit_from_the_top():
    shown = detect.excerpt(email_text(body="word " * 5000))
    assert len(shown) <= detect.MAX_PROMPT_CHARS and shown.startswith("Subject:")


# ----------------------------------------------------------------- duplicates

async def test_a_redelivered_event_is_a_no_op_and_costs_no_second_model_call(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id)
    llm = FakeLlm()
    assert await run(event, llm) == "stored"
    assert await run(event, llm) == "duplicate_event"
    assert len(llm.calls) == 1 and len(await rows(db)) == 1


async def test_two_workers_handling_the_same_event_at_once_store_one_row(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id)
    results = await asyncio.gather(run(event, FakeLlm()), run(event, FakeLlm()), run(event, FakeLlm()))
    # Exactly one stores. The others are stopped by whichever duplicate
    # check sees the winner's row first - the same email, or the same
    # deadline - which depends on timing (a slower CI machine hit the second).
    assert sorted(results).count("stored") == 1 and set(results) <= {"stored", "duplicate_event", "same_deadline"}
    # One suggestion the user can see. Known gap: when the same-deadline
    # check wins the race it also records a SUPPRESSED row for this same
    # email (deadline_suggestions has no unique (user_id, source_id)).
    assert len([r for r in await rows(db) if r.status != "SUPPRESSED"]) == 1


async def test_a_second_email_in_the_same_thread_about_the_same_deadline_is_suppressed(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    llm = FakeLlm()
    assert await run(await add_email(db, user_id, thread_id="t1"), llm) == "stored"
    assert await run(await add_email(db, user_id, thread_id="t1"), llm) == "same_deadline"
    assert len(llm.calls) == 2                                                  # read first, THEN compared
    first, second = await rows(db)
    assert (second.status, second.suppressed_reason, second.due_date) == ("SUPPRESSED", "same_deadline", first.due_date)


async def test_a_correction_in_the_same_thread_with_a_new_date_is_not_ignored(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    original, first = bill(due="November 14, 2026")
    moved, second = bill(due="December 1, 2026")
    assert await run(await add_email(db, user_id, thread_id="t1", content=original), FakeLlm(first)) == "stored"
    assert await run(await add_email(db, user_id, thread_id="t1", content=moved), FakeLlm(second)) == "stored"
    assert [r.due_date.isoformat() for r in await rows(db)] == ["2026-11-14", "2026-12-01"]


async def test_the_same_thread_in_another_users_mailbox_is_not_a_duplicate(db, make_user, deadlines_on):
    user_id, phone = await setup(db, make_user, deadlines_on)
    other_id, other_phone = await make_user()
    deadlines_on(f"{phone},{other_phone}")
    assert await run(await add_email(db, user_id, thread_id="t1"), FakeLlm()) == "stored"
    assert await run(await add_email(db, other_id, thread_id="t1"), FakeLlm()) == "stored"


async def test_five_provider_reminders_in_separate_threads_make_one_suggestion(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    llm = FakeLlm()
    outcomes = [await run(await add_email(db, user_id, thread_id=f"t{i}"), llm) for i in range(5)]
    assert outcomes == ["stored"] + ["same_deadline"] * 4
    statuses = [(r.status, r.suppressed_reason) for r in await rows(db)]
    assert statuses.count(("PENDING", None)) == 1 and statuses.count(("SUPPRESSED", "same_deadline")) == 4


async def test_a_sparse_reminder_in_the_same_thread_is_the_same_bill(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    sparse = email_text(body="Reminder: your payment is due by November 14, 2026.")
    sparse_answer = deadline_json(amount=None, evidence="your payment is due by November 14, 2026")
    assert await run(await add_email(db, user_id, thread_id="t1"), FakeLlm()) == "stored"
    assert await run(await add_email(db, user_id, thread_id="t1", content=sparse), FakeLlm(sparse_answer)) == "same_deadline"


async def test_a_sparse_reminder_in_a_new_thread_is_asked_about_rather_than_assumed_to_be_the_same(db, make_user, deadlines_on):
    """Nothing positively ties it to the first email, and a wrongly suppressed bill is worse than a repeated question."""
    user_id, _ = await setup(db, make_user, deadlines_on)
    sparse = email_text(body="Reminder: your payment is due by November 14, 2026.")
    sparse_answer = deadline_json(amount=None, evidence="your payment is due by November 14, 2026")
    assert await run(await add_email(db, user_id, thread_id="t1"), FakeLlm()) == "stored"
    assert await run(await add_email(db, user_id, thread_id="t2", content=sparse), FakeLlm(sparse_answer)) == "stored"


async def test_two_generic_reminders_with_no_identifiers_at_all_are_the_same_bill(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    sparse = email_text(body="Reminder: your payment is due by November 14, 2026.")
    answer = deadline_json(amount=None, evidence="your payment is due by November 14, 2026")
    assert await run(await add_email(db, user_id, thread_id="t1", content=sparse), FakeLlm(answer)) == "stored"
    assert await run(await add_email(db, user_id, thread_id="t2", content=sparse), FakeLlm(answer)) == "same_deadline"


async def test_two_cards_from_one_bank_due_the_same_day_are_two_suggestions(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    first, a1 = bill(account="ending 4417")
    second, a2 = bill(account="ending 9921")
    assert await run(await add_email(db, user_id, thread_id="t1", content=first), FakeLlm(a1)) == "stored"
    assert await run(await add_email(db, user_id, thread_id="t2", content=second), FakeLlm(a2)) == "stored"
    assert [(r.status, r.account_ref) for r in await rows(db)] == [("PENDING", "4417"), ("PENDING", "9921")]


async def test_a_card_and_a_bill_with_no_account_are_not_merged(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    with_account, a1 = bill(amount="$84.20", account="ending 1111")
    without, a2 = bill(amount="$61.05")
    assert await run(await add_email(db, user_id, thread_id="t1", content=with_account), FakeLlm(a1)) == "stored"
    assert await run(await add_email(db, user_id, thread_id="t2", content=without), FakeLlm(a2)) == "stored"


async def test_electricity_and_gas_from_one_provider_are_two_suggestions(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    electricity, a1 = bill(amount="$84.20")
    gas, a2 = bill(amount="$61.05")
    assert await run(await add_email(db, user_id, thread_id="t1", content=electricity), FakeLlm(a1)) == "stored"
    assert await run(await add_email(db, user_id, thread_id="t2", content=gas), FakeLlm(a2)) == "stored"
    assert len([r for r in await rows(db) if r.status == "PENDING"]) == 2


async def test_the_same_number_in_another_currency_is_a_different_bill(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    dollars, a1 = bill(amount="$100.00")
    euros, a2 = bill(amount="€100.00")
    assert await run(await add_email(db, user_id, thread_id="t1", content=dollars), FakeLlm(a1)) == "stored"
    assert await run(await add_email(db, user_id, thread_id="t2", content=euros), FakeLlm(a2)) == "stored"
    assert sorted(r.amount_norm for r in await rows(db)) == ["EUR 100.00", "USD 100.00"]


async def test_the_same_bill_with_the_currency_written_two_ways_is_one_bill(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    symbol, a1 = bill(amount="$100.00")
    code, a2 = bill(amount="USD 100.00")
    assert await run(await add_email(db, user_id, thread_id="t1", content=symbol), FakeLlm(a1)) == "stored"
    assert await run(await add_email(db, user_id, thread_id="t2", content=code), FakeLlm(a2)) == "same_deadline"


async def test_a_bill_due_one_day_later_is_a_different_obligation_not_a_duplicate(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    first, a1 = bill(due="November 14, 2026")
    second, a2 = bill(due="November 15, 2026")
    assert await run(await add_email(db, user_id, thread_id="t1", content=first), FakeLlm(a1)) == "stored"
    assert await run(await add_email(db, user_id, thread_id="t2", content=second), FakeLlm(a2)) == "stored"


async def test_the_same_amount_and_date_from_a_different_sender_is_a_different_bill(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    llm = FakeLlm()
    assert await run(await add_email(db, user_id, thread_id="t1"), llm) == "stored"
    other = await add_email(db, user_id, thread_id="t2", sender="Gas Co <bills@gasco.com>",
                            content=email_text(sender="Gas Co <bills@gasco.com>"))
    assert await run(other, llm) == "stored"


async def test_subdomains_of_one_sender_count_as_one_sender(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    llm = FakeLlm()
    assert await run(await add_email(db, user_id, thread_id="t1", sender="a@billing.acme.com"), llm) == "stored"
    assert await run(await add_email(db, user_id, thread_id="t2", sender="b@mail.acme.com"), llm) == "same_deadline"


@pytest.mark.parametrize("status", ["DECLINED", "EXPIRED", "ACCEPTED", "OPEN"])
async def test_a_bill_already_answered_or_lapsed_is_never_asked_about_again(db, make_user, deadlines_on, status):
    user_id, _ = await setup(db, make_user, deadlines_on)
    llm = FakeLlm()
    await run(await add_email(db, user_id, thread_id="t1"), llm)
    await update_row(db, (await only_row(db)).id, status=status)
    assert await run(await add_email(db, user_id, thread_id="t2"), llm) == "same_deadline"
    assert await run(await add_email(db, user_id, thread_id="t1"), llm) == "same_deadline"


async def test_a_failed_send_does_not_block_a_later_email_about_the_same_bill(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    llm = FakeLlm()
    await run(await add_email(db, user_id, thread_id="t1"), llm)
    await update_row(db, (await only_row(db)).id, status="FAILED", delivery_state="FAILED")
    assert await run(await add_email(db, user_id, thread_id="t2"), llm) == "stored"


async def test_once_the_deadline_has_passed_the_old_row_no_longer_matters(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    llm = FakeLlm()
    await run(await add_email(db, user_id, thread_id="t1"), llm)
    await update_row(db, (await only_row(db)).id, due_date=date(2026, 10, 1))        # that deadline is long gone
    assert await run(await add_email(db, user_id, thread_id="t1"), llm) == "stored"


async def test_suppressed_rows_are_not_written_for_a_sender_that_merely_looks_familiar(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    llm = FakeLlm(default=NO_DEADLINE)
    for index in range(3):
        await run(await add_email(db, user_id, thread_id=f"t{index}"), llm)
    assert await rows(db) == []


# ------------------------------------------------------------------ the funnel

async def test_every_outcome_is_counted_so_the_funnel_can_be_measured(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    llm = FakeLlm(NO_DEADLINE, deadline_json(), deadline_json(), deadline_json(already_handled=True))
    await run(await add_email(db, user_id, content=email_text(body="Weekly newsletter, nothing due.")), llm)       # no_keywords
    await run(await add_email(db, user_id, thread_id="a"), llm)                                                     # no_deadline
    await run(await add_email(db, user_id, thread_id="b"), llm)                                                     # stored
    await run(await add_email(db, user_id, thread_id="c"), llm)                                                     # same_deadline
    await run(await add_email(db, user_id, thread_id="d", labels=("SENT",)), llm)                                   # from_self
    assert await funnel(db) == {"no_keywords": 1, "no_deadline": 1, "stored": 1, "same_deadline": 1, "from_self": 1}


async def test_mail_that_is_not_for_deadlines_is_not_counted_at_all(db, make_user, deadlines_on, explicit_opt_in):
    user_id, _ = await setup(db, make_user, deadlines_on, opted_in=False)
    other, _ = await make_user()
    await run(await add_email(db, user_id), FakeLlm())                                  # not opted in
    await run(await add_email(db, other), FakeLlm())                                    # not allowlisted
    await run(await add_email(db, user_id, source_type="CALENDAR_EVENT"), FakeLlm())    # not mail
    assert await funnel(db) == {}


async def test_a_failed_count_never_breaks_the_handler(db, make_user, deadlines_on, monkeypatch):
    from wi_nudges.deadlines import store

    async def broken(*args, **kwargs):
        raise RuntimeError("stats table missing")

    user_id, _ = await setup(db, make_user, deadlines_on)
    monkeypatch.setattr(store, "count_outcome", broken)
    assert await run(await add_email(db, user_id), FakeLlm()) == "stored"
    assert len(await rows(db)) == 1


# ------------------------------------------------------------------- wiring

async def test_the_consumer_reads_gmail_only(db):
    assert ingestion_consumer.SOURCE_TYPES == ["GMAIL_MESSAGE"] and ingestion_consumer.CONSUMER_NAME == "wi_nudges"


async def test_the_kafka_handler_runs_the_same_intake(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id)
    await intake.make_handler(FakeLlm(), "m", clock=lambda: NOW)(event, event.content)
    assert (await only_row(db)).status == "PENDING"
