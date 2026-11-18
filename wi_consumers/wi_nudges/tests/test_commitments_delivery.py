"""Asking about a commitment: the shared sender with a category. Caps are per
type, the open question slot is shared, wording is specific unless sensitive,
templates and the one-time disclosure."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from wi_common.config import get_settings
from wi_common.db.models import GoogleConnection, GoogleConnectionStatus, NudgePreference, PendingAgentAction, SuggestionPreference
from wi_meta import Unknown
from wi_nudges import payloads
from wi_nudges.commitments import intake as cm
from wi_nudges.config import get_config
from wi_nudges.deadlines import intake as dl_intake
from wi_nudges.deadlines import sender as dl

from .commitment_helpers import add_sent, commitment_json, sent_text
from .conftest import FakeSender
from .deadline_helpers import FakeLlm, add_email, rows, update_row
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
    "On Thu, Oct 29 you emailed Sarah Chen: “I'll send the proposal by Monday.” That looks due Monday, November 2. "
    "Want a reminder on Sunday, November 1 at 9:00 AM? Reply YES, NO or DETAILS."
)
DISCLOSURE = ' I noticed this in an email you sent. Say "stop suggesting promises" any time.'


@pytest.fixture
def live(monkeypatch):
    def turn_on(*phones, send=True, deadlines=False):
        flags = get_settings().feature_flags
        monkeypatch.setattr(flags, "nudges_commitments_enabled", True)
        monkeypatch.setattr(flags, "nudges_allowlist", ",".join(phones))
        monkeypatch.setattr(flags, "nudges_commitments_send_enabled", send)
        if deadlines:
            monkeypatch.setattr(flags, "nudges_deadlines_enabled", True)
            monkeypatch.setattr(flags, "nudges_allowlist", ",".join(phones))
            monkeypatch.setattr(flags, "nudges_deadlines_send_enabled", True)
    return turn_on


async def promise(db, user_id, thread="t1", body=None, answer=None, now=NOW, **kw):
    """A real PENDING commitment made by the intake path."""
    event = await add_sent(db, user_id, thread_id=thread, content=sent_text(body=body) if body else None, **kw)
    outcome = await cm.handle(event, event.content, FakeLlm(default=answer or commitment_json()), "m", now)
    assert outcome == "stored", outcome
    return [r for r in await rows(db, user_id) if r.source_id == event.source_id][0]


async def run(sender, now=NOW):
    return await dl.run_once(sender, "w1", now)


async def pendings(db):
    async with db.session() as session:
        return list((await session.execute(select(PendingAgentAction))).scalars().all())


# --------------------------------------------------------------------- sending

async def test_shadow_mode_stores_but_never_messages(db, make_user, live):
    user_id, phone = await make_user()
    live(phone, send=False)
    await promise(db, user_id)
    sender = FakeSender()
    await run(sender)
    assert sender.calls == [] and (await rows(db))[0].status == "PENDING"


async def test_the_first_question_names_the_person_quotes_the_sentence_and_carries_the_disclosure(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await promise(db, user_id)
    sender = FakeSender()
    stats = await run(sender)
    assert stats.sent == 1 and sender.calls == [("text", phone.lstrip("+"), QUESTION + DISCLOSURE)]
    row = (await rows(db))[0]
    assert (row.status, row.delivery_state) == ("OPEN", "SENT") and row.wamid == "wamid.1"
    assert [p.kind for p in await pendings(db)] == ["nudge_deadline_suggestion"]


async def test_the_disclosure_is_said_once_per_user(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone)
    monkeypatch.setattr(get_config(), "commitment_daily_cap", 5)
    first = await promise(db, user_id, thread="t1")
    sender = FakeSender()
    await run(sender)
    await update_row(db, first.id, status="DECLINED")
    second = "I'll call you by Tuesday."
    await promise(db, user_id, thread="t2", body=second, answer=commitment_json(evidence=second, due_expression="by Tuesday", due_date_guess="2026-11-03"))
    await run(sender, NOW + timedelta(minutes=10))
    assert len(sender.calls) == 2 and DISCLOSURE in sender.calls[0][2] and DISCLOSURE not in sender.calls[1][2]
    async with db.session() as session:
        pref = (await session.execute(select(SuggestionPreference))).scalar_one()
    assert pref.category == "commitment" and pref.disclosed_at is not None


async def test_a_sensitive_promise_is_generic_on_the_lock_screen(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    body = "I'll send the invoice for $500 by Monday."
    await promise(db, user_id, body=body, answer=commitment_json(evidence=body))
    sender = FakeSender()
    await run(sender)
    text = sender.calls[0][2]
    assert text.startswith("An email you sent says you'd do something by Monday, November 2. Want a reminder on Sunday, November 1")
    assert "Sarah" not in text and "invoice" not in text and "$" not in text


async def test_a_guessed_time_zone_is_named_and_gets_the_narrower_hours(db, make_user, live, send_window):
    user_id, phone = await make_user()
    live(phone)
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).timezone_source = "calendar"
    await promise(db, user_id)
    sender = FakeSender()
    assert (await run(sender, NOW + timedelta(hours=4))).held_reasons == {"outside_send_hours": 1}     # 7 PM local is outside 10-18
    await run(sender)                                                                                  # 3 PM local is inside
    assert "9:00 AM Pacific time" in sender.calls[0][2] and 'say "change my time zone"' in sender.calls[0][2]


# ------------------------------------------------------------------- templates

async def closed_window_user(make_user, live, **kw):
    user_id, phone = await make_user(window_open=False)
    live(phone, **kw)
    return user_id, phone


async def test_outside_the_window_a_commitment_waits_until_its_template_is_approved(db, make_user, live):
    user_id, phone = await closed_window_user(make_user, live)
    await promise(db, user_id)
    sender = FakeSender()
    assert (await run(sender)).held_reasons == {"whatsapp_window_closed": 1} and sender.calls == []


async def test_an_approved_template_carries_the_values_and_the_stop_button(db, make_user, live, monkeypatch):
    user_id, phone = await closed_window_user(make_user, live)
    monkeypatch.setattr(get_config(), "commitment_templates_approved", True)
    await promise(db, user_id)
    sender = FakeSender()
    await run(sender)
    kind, _, name, params, buttons = sender.calls[0]
    assert (kind, name) == ("template", "wi_commitment_suggestion_v1")
    assert params == ["Thu, Oct 29", "Sarah Chen", "“I'll send the proposal by Monday.”", "on Sunday, November 1 at 9:00 AM"]
    assert [payloads.decode(b).arg for b in buttons] == ["y", "n", "s"]          # Yes, remind me / No thanks / Don't suggest again


async def test_a_sensitive_promise_uses_the_generic_template(db, make_user, live, monkeypatch):
    user_id, phone = await closed_window_user(make_user, live)
    monkeypatch.setattr(get_config(), "commitment_templates_approved", True)
    body = "I'll send the invoice by Monday."
    await promise(db, user_id, body=body, answer=commitment_json(evidence=body))
    sender = FakeSender()
    await run(sender)
    _, _, name, params, _ = sender.calls[0]
    assert name == "wi_commitment_generic_v1" and params == ["Monday, November 2", "on Sunday, November 1 at 9:00 AM"]


async def test_a_template_variable_never_holds_a_line_break(db, make_user, live, monkeypatch):
    user_id, phone = await closed_window_user(make_user, live)
    monkeypatch.setattr(get_config(), "commitment_templates_approved", True)
    body = "I'll send the\nproposal   by Monday."
    await promise(db, user_id, body=body, answer=commitment_json(evidence="I'll send the\nproposal   by Monday."))
    sender = FakeSender()
    await run(sender)
    assert all("\n" not in p and "   " not in p for p in sender.calls[0][3])


# ----------------------------------------------------------------- limits

async def test_each_type_has_its_own_daily_cap(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone, deadlines=True)
    deadline_event = await add_email(db, user_id, thread_id="d1")
    assert await dl_intake.handle(deadline_event, deadline_event.content, FakeLlm(), "m", NOW) == "stored"
    first = await promise(db, user_id, thread="c1")
    sender = FakeSender()
    await run(sender)                                                       # one question goes out (the soonest-due one)
    asked = [r for r in await rows(db) if r.delivery_state == "SENT"]
    assert len(asked) == 1
    await update_row(db, asked[0].id, status="DECLINED")
    await run(sender, NOW + timedelta(minutes=10))                          # the OTHER type is still within its own allowance
    assert len(sender.calls) == 2 and {r.category for r in await rows(db) if r.delivery_state == "SENT"} == {"deadline", "commitment"}
    second = "I'll call you by Tuesday."
    await promise(db, user_id, thread="c2", body=second, answer=commitment_json(evidence=second, due_expression="by Tuesday", due_date_guess="2026-11-03"))
    for row in await rows(db):
        if row.status == "OPEN":
            await update_row(db, row.id, status="DECLINED")
    stats = await run(sender, NOW + timedelta(minutes=20))                  # a second commitment today: over that type's cap
    assert stats.held_reasons == {"daily_limit": 1} and len(sender.calls) == 2
    await run(sender, NOW + timedelta(hours=19))                            # next morning
    assert len(sender.calls) == 3 and first.id != (await rows(db))[-1].id


async def test_one_open_question_at_a_time_across_types(db, make_user, live):
    user_id, phone = await make_user()
    live(phone, deadlines=True)
    deadline_event = await add_email(db, user_id, thread_id="d1")
    await dl_intake.handle(deadline_event, deadline_event.content, FakeLlm(), "m", NOW)
    sender = FakeSender()
    await run(sender)                                                       # the deadline question is open
    await promise(db, user_id, thread="c1")
    stats = await run(sender, NOW + timedelta(minutes=5))
    assert stats.held_reasons == {"another_question_open": 1} and len(sender.calls) == 1


async def test_no_question_while_anything_else_is_waiting_on_an_answer(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    async with db.session() as session:
        session.add(PendingAgentAction(user_id=user_id, kind="send_email", payload={"to": "a@b.c"}, status="PENDING",
                                       expires_at=NOW + timedelta(hours=2)))
    await promise(db, user_id)
    sender = FakeSender()
    assert (await run(sender)).held_reasons == {"another_question_open": 1} and sender.calls == []


async def test_the_soonest_due_promise_is_asked_first(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    later = "I'll send it by next Wednesday."
    await promise(db, user_id, thread="late", body=later, answer=commitment_json(evidence=later, due_expression="next Wednesday", due_date_guess="2026-11-04"))
    await promise(db, user_id, thread="soon")
    sender = FakeSender()
    await run(sender)
    assert "Monday, November 2" in sender.calls[0][2]


async def test_a_question_is_never_sent_mid_conversation(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone)
    monkeypatch.setattr(get_config(), "deadline_conversation_idle_seconds", 240)
    await promise(db, user_id)
    sender = FakeSender()
    assert (await run(sender, NOW + timedelta(seconds=60))).held_reasons == {"conversation_active": 1}
    await run(sender, NOW + timedelta(seconds=300))
    assert len(sender.calls) == 1


async def test_a_promise_is_dropped_when_the_email_is_too_old_by_send_time(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await promise(db, user_id)
    sender = FakeSender()
    stats = await run(sender, NOW + timedelta(days=3))
    row = (await rows(db))[0]
    assert sender.calls == [] and stats.expired == 1 and (row.status, row.last_error_code) == ("EXPIRED", "stale")


async def test_a_user_who_turned_the_category_off_after_it_was_stored_is_never_asked(db, make_user, live):
    from wi_nudges.commitments import store as commit_store
    user_id, phone = await make_user()
    live(phone)
    await promise(db, user_id)
    async with db.session() as session:
        await commit_store.set_suppressed(session, user_id, "commitment", True, NOW)
    sender = FakeSender()
    await run(sender)
    row = (await rows(db))[0]
    assert sender.calls == [] and (row.status, row.suppressed_reason) == ("SUPPRESSED", "category_off")


# --------------------------------------------------------------- source lifecycle

async def set_connection(db, user_id, status):
    async with db.session() as session:
        for connection in (await session.execute(select(GoogleConnection).where(GoogleConnection.user_id == user_id))).scalars():
            connection.status = status


async def test_disconnecting_gmail_withdraws_unasked_suggestions_of_both_types(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await promise(db, user_id)
    await set_connection(db, user_id, GoogleConnectionStatus.DISCONNECTED)
    sender = FakeSender()
    await run(sender)
    row = (await rows(db))[0]
    assert sender.calls == [] and (row.status, row.suppressed_reason) == ("SUPPRESSED", "source_gone")


async def test_gmail_needing_reauth_freezes_suggestions_instead_of_withdrawing_them(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await promise(db, user_id)
    await set_connection(db, user_id, GoogleConnectionStatus.REAUTH_REQUIRED)
    sender = FakeSender()
    assert (await run(sender)).held_reasons == {"source_needs_reauth": 1}
    assert sender.calls == [] and (await rows(db))[0].status == "PENDING"
    await set_connection(db, user_id, GoogleConnectionStatus.ACTIVE)               # reconnected: it is asked
    await run(sender)
    assert len(sender.calls) == 1


# ---------------------------------------------------------------- crash safety

async def test_an_unknown_outcome_is_never_resent_and_still_uses_the_days_allowance(db, make_user, live):
    user_id, phone = await make_user()
    live(phone)
    await promise(db, user_id)
    sender = FakeSender(results=[Unknown("TimeoutError")])
    stats = await run(sender)
    assert stats.unknown == 1
    await run(sender, NOW + timedelta(minutes=10))
    assert len(sender.calls) == 1 and (await rows(db))[0].delivery_state == "UNKNOWN"


async def test_the_disclosure_is_not_repeated_after_an_unknown_first_send(db, make_user, live, monkeypatch):
    user_id, phone = await make_user()
    live(phone)
    monkeypatch.setattr(get_config(), "commitment_daily_cap", 5)
    first = await promise(db, user_id, thread="t1")
    await run(FakeSender(results=[Unknown("x")]))
    await update_row(db, first.id, status="DECLINED")
    second = "I'll call you by Tuesday."
    await promise(db, user_id, thread="t2", body=second, answer=commitment_json(evidence=second, due_expression="by Tuesday", due_date_guess="2026-11-03"))
    sender = FakeSender()
    await run(sender, NOW + timedelta(minutes=10))
    assert DISCLOSURE not in sender.calls[0][2]
