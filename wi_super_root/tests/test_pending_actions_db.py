"""The pending-action store against a real Postgres: drafting, the shared
confirm/cancel arbitration across kinds (email, calendar, food order,
reminder questions), expiry, and the one-line description the confirmation
classifier is given. The pure decision function is in test_pending_actions.py."""
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import select

from wi_common.config import get_settings
from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_super_root.drafts import pending as pa
from wi_super_root.tests._pg import add_user, bound_database, needs_db

pytestmark = needs_db


@pytest_asyncio.fixture
async def db():
    async with bound_database(PendingAgentAction) as manager:
        yield manager


@pytest.fixture
def nudges_on():
    flags = get_settings().feature_flags
    saved = flags.nudges_plumbing_enabled
    flags.nudges_plumbing_enabled = True
    yield
    flags.nudges_plumbing_enabled = saved


@pytest.fixture
def nudges_off():
    flags = get_settings().feature_flags
    saved = flags.nudges_plumbing_enabled
    flags.nudges_plumbing_enabled = False
    yield
    flags.nudges_plumbing_enabled = saved


async def _add(db, user_id, kind, payload=None, minutes=30, status=PendingActionStatus.PENDING):
    async with db.session() as session:
        session.add(PendingAgentAction(
            user_id=user_id, kind=kind, payload=payload or {}, status=status,
            expires_at=datetime.now(UTC) + timedelta(minutes=minutes),
        ))


async def _resolve(db, user_id, own_kind, verb="confirm", check_expiry=True):
    async with db.session() as session:
        return await pa.resolve_pending(
            session, user_id, own_kind, pa.other_write_kinds(own_kind),
            pa.label_for(own_kind), "item", verb, check_expiry,
        )


async def _statuses(db, user_id):
    async with db.session() as session:
        rows = (await session.execute(
            select(PendingAgentAction).where(PendingAgentAction.user_id == user_id)
        )).scalars().all()
    return {row.kind: row.status for row in rows}


# --- drafting ----------------------------------------------------------------

async def test_a_draft_is_stored_pending_with_its_ttl(db):
    user_id = await add_user(db)
    before = datetime.now(UTC)
    await pa.create_pending_action(user_id, "send_email", {"to": "a@example.test"}, ttl_minutes=15)

    async with db.session() as session:
        row = (await session.execute(select(PendingAgentAction))).scalars().one()
    assert row.kind == "send_email" and row.status == PendingActionStatus.PENDING
    assert row.payload == {"to": "a@example.test"}
    assert before + timedelta(minutes=14) < row.expires_at < datetime.now(UTC) + timedelta(minutes=16)


# --- confirm / cancel arbitration ---------------------------------------------

async def test_confirming_the_one_pending_draft_of_your_own_kind_returns_it(db, nudges_off):
    user_id = await add_user(db)
    await _add(db, user_id, "send_email", {"to": "a@example.test"})
    action = await _resolve(db, user_id, "send_email")
    assert isinstance(action, PendingAgentAction) and action.kind == "send_email"


async def test_nothing_pending_says_so(db, nudges_off):
    user_id = await add_user(db)
    assert await _resolve(db, user_id, "create_event") == "There's no pending draft calendar event draft to confirm."


async def test_another_users_draft_is_never_found(db, nudges_off):
    owner = await add_user(db)
    stranger = await add_user(db, phone_number="+14155550999")
    await _add(db, owner, "send_email")
    assert isinstance(await _resolve(db, stranger, "send_email"), str)


async def test_the_wrong_tool_points_at_what_is_actually_pending(db, nudges_off):
    """A bare 'yes' routed to the calendar tool while only an email is pending
    must not act on the email - it names it instead."""
    user_id = await add_user(db)
    await _add(db, user_id, "send_email")
    message = await _resolve(db, user_id, "create_event")
    assert message == ("There's no pending draft calendar event draft to confirm - "
                       "did you mean to confirm the pending email draft instead?")


async def test_two_kinds_pending_is_ambiguous_and_lists_both(db, nudges_off):
    user_id = await add_user(db)
    await _add(db, user_id, "send_email")
    await _add(db, user_id, "place_food_order")
    message = await _resolve(db, user_id, "send_email", verb="cancel", check_expiry=False)
    assert message == ("You have more than one pending item right now - say which one "
                       "(the email draft or the food order) to cancel.")
    # Nothing was touched.
    assert set((await _statuses(db, user_id)).values()) == {PendingActionStatus.PENDING}


async def test_an_expired_draft_of_another_kind_does_not_make_it_ambiguous(db, nudges_off):
    user_id = await add_user(db)
    await _add(db, user_id, "send_email", minutes=-60)
    await _add(db, user_id, "create_event")
    action = await _resolve(db, user_id, "create_event")
    assert isinstance(action, PendingAgentAction) and action.kind == "create_event"


async def test_confirmed_or_cancelled_drafts_no_longer_count(db, nudges_off):
    user_id = await add_user(db)
    await _add(db, user_id, "send_email", status=PendingActionStatus.CANCELLED)
    await _add(db, user_id, "create_event")
    action = await _resolve(db, user_id, "create_event")
    assert isinstance(action, PendingAgentAction)


async def test_reminder_questions_join_the_arbitration_when_nudges_are_on(db, nudges_on):
    user_id = await add_user(db)
    await _add(db, user_id, "create_event")
    await _add(db, user_id, "nudge_cancel", {"summary": "Cancel 'call Mom'?"})
    message = await _resolve(db, user_id, "create_event")
    assert "the calendar event draft or the reminder question" in message


async def test_reminder_questions_are_invisible_when_nudges_are_off(db, nudges_off):
    user_id = await add_user(db)
    await _add(db, user_id, "create_event")
    await _add(db, user_id, "nudge_cancel", {"summary": "Cancel 'call Mom'?"})
    action = await _resolve(db, user_id, "create_event")
    assert isinstance(action, PendingAgentAction) and action.kind == "create_event"


async def test_a_lone_pending_reminder_question_is_named_to_the_email_tool(db, nudges_on):
    user_id = await add_user(db)
    await _add(db, user_id, "nudge_modify_series", {"summary": "This one or all future?"})
    message = await _resolve(db, user_id, "send_email")
    assert message.endswith("did you mean to confirm the pending reminder question instead?")


# --- expiry, at the moment of confirming ----------------------------------------

async def test_confirm_marks_a_just_expired_draft_expired(db, nudges_off, monkeypatch):
    """The draft was live when it was looked up but past its TTL by the time
    the confirm checks it - it is flipped to EXPIRED, not sent."""
    user_id = await add_user(db)
    await _add(db, user_id, "send_email", minutes=1)
    real_now = datetime.now(UTC)

    class _Later(datetime):
        calls = 0

        @classmethod
        def now(cls, tz=None):
            cls.calls += 1
            # first call: find_pending_action (still live); later: the expiry check
            return real_now if cls.calls == 1 else real_now + timedelta(minutes=5)

    monkeypatch.setattr(pa, "datetime", _Later)
    message = await _resolve(db, user_id, "send_email")
    assert message == "That draft has expired - ask me to draft it again."
    assert await _statuses(db, user_id) == {"send_email": PendingActionStatus.EXPIRED}


async def test_cancel_does_not_check_expiry(db, nudges_off, monkeypatch):
    user_id = await add_user(db)
    await _add(db, user_id, "send_email", minutes=1)
    real_now = datetime.now(UTC)

    class _Later(datetime):
        calls = 0

        @classmethod
        def now(cls, tz=None):
            cls.calls += 1
            return real_now if cls.calls == 1 else real_now + timedelta(minutes=5)

    monkeypatch.setattr(pa, "datetime", _Later)
    action = await _resolve(db, user_id, "send_email", verb="cancel", check_expiry=False)
    assert isinstance(action, PendingAgentAction)
    assert await _statuses(db, user_id) == {"send_email": PendingActionStatus.PENDING}


# --- what the confirmation classifier is told -----------------------------------

async def test_describe_names_the_single_pending_thing(db, nudges_off):
    user_id = await add_user(db)
    await _add(db, user_id, "create_event",
               {"summary": "Standup", "start_iso": "2026-11-20T09:00", "end_iso": "2026-11-20T09:15"})
    assert await pa.describe_single_pending_action(user_id) == (
        "a calendar event 'Standup' from 2026-11-20T09:00 to 2026-11-20T09:15")


async def test_describe_is_none_when_nothing_or_several_kinds_are_pending(db, nudges_off):
    user_id = await add_user(db)
    assert await pa.describe_single_pending_action(user_id) is None
    await _add(db, user_id, "send_email", {"to": "a@example.test", "subject": "hi"})
    await _add(db, user_id, "create_event", {"summary": "x", "start_iso": "a", "end_iso": "b"})
    assert await pa.describe_single_pending_action(user_id) is None


async def test_describe_includes_a_reminder_question_only_with_nudges_on(db, nudges_on):
    user_id = await add_user(db)
    await _add(db, user_id, "nudge_pending_create", {"summary": "Which day?"})
    assert await pa.describe_single_pending_action(user_id) == "a reminder question - Which day?"


@pytest.mark.parametrize(("kind", "payload", "expected"), [
    ("send_email", {"to": "a@x.test", "subject": "Hi"}, "an email to a@x.test with subject 'Hi'"),
    ("send_email", {"to": "a@x.test", "subject": "Re: Hi", "thread_id": "t1", "replying_to": "Ravi"},
     "a reply to Ravi, sent to a@x.test"),
    ("send_email", {"to": "a@x.test", "subject": "Re: Hi", "thread_id": "t1"}, "a reply to a@x.test, sent to a@x.test"),
    ("respond_event", {"response": "accepted", "summary": "Sync", "start_iso": "9am"}, "to accept the invite 'Sync' at 9am"),
    ("respond_event", {"response": "tentative", "summary": "Sync", "start_iso": "9am"},
     "to reply maybe to the invite 'Sync' at 9am"),
    ("respond_event", {"response": "weird", "summary": "Sync", "start_iso": "9am"}, "to answer the invite 'Sync' at 9am"),
    ("place_food_order", {"restaurant_name": "Meghana", "to_pay": "₹420"}, "a food order from Meghana totalling ₹420"),
    ("place_food_order", {}, "a food order from the restaurant totalling an unknown amount"),
    ("nudge_cancel", {}, "a reminder question - waiting for an answer"),
    ("delete_event", {"summary": "Gym", "start_iso": "a", "end_iso": "b"}, "a calendar event 'Gym' from a to b"),
])
def test_describe_wording_per_kind(kind, payload, expected):
    assert pa._describe(PendingAgentAction(kind=kind, payload=payload)) == expected


def test_labels_fall_back_for_unknown_kinds():
    assert pa.label_for("respond_event") == "invite reply"
    assert pa.label_for("mystery") == "pending item"
    assert pa.label_for("mystery", "thing") == "thing"
    assert "send_email" not in pa.other_write_kinds("send_email")
    assert len(pa.other_write_kinds("send_email")) == len(pa.WRITE_KINDS) - 1
