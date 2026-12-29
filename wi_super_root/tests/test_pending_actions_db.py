"""What is waiting for the user's answer, against a real Postgres: drafting,
which items count (kinds, users, expiry, status, the Nudges plumbing), and
which one a yes or no acts on (pending.choose, waiting/drafts.py). The one
yes/no step itself is in test_pending_actions.py."""
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import select

from wi_common.config import get_settings
from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_super_root.agent.memory.chat import threads
from wi_super_root.agent.waiting import store as pa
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


async def _choose(db, user_id, item="", verb="confirm"):
    async with db.session() as session:
        return await pa.choose(session, user_id, item, verb)


async def _live(db, user_id):
    async with db.session() as session:
        return await pa.live_items(session, user_id)


async def _statuses(db, user_id):
    async with db.session() as session:
        rows = (await session.execute(
            select(PendingAgentAction).where(PendingAgentAction.user_id == user_id)
        )).scalars().all()
    return {row.kind: row.status for row in rows}


# --- drafting ----------------------------------------------------------------

async def test_a_draft_is_stored_pending_with_its_ttl(db):
    user_id = await add_user(db)
    await pa.create_pending_action(user_id, "send_email", {"to": "a@x.test"}, ttl_minutes=60)
    [row] = await _live(db, user_id)
    # Stamped with where it was asked: outside a web turn, WhatsApp.
    assert row.status == PendingActionStatus.PENDING and row.payload == {"to": "a@x.test", "channel": "whatsapp"}
    assert timedelta(minutes=59) < row.expires_at - datetime.now(UTC) <= timedelta(minutes=60)


# --- WhatsApp and the website are separate conversations --------------------------

async def test_a_question_asked_on_one_channel_is_answered_there_only(db, nudges_off):
    user_id = await add_user(db)
    await pa.create_pending_action(user_id, "send_email", {"to": "from-whatsapp"}, ttl_minutes=60)
    with threads.on_channel(threads.WEB):
        await pa.create_pending_action(user_id, "send_email", {"to": "from-web"}, ttl_minutes=60)
    await _add(db, user_id, "send_email", {"to": "older, no channel"})

    assert {a.payload["to"] for a in await _live(db, user_id)} == {"from-whatsapp", "older, no channel"}
    async with db.session() as session:
        assert {a.payload["to"] for a in await pa.candidate_items(session, user_id)} == {"from-whatsapp", "older, no channel"}
    with threads.on_channel(threads.WEB):
        assert {a.payload["to"] for a in await _live(db, user_id)} == {"from-web", "older, no channel"}
        async with db.session() as session:
            assert {a.payload["to"] for a in await pa.candidate_items(session, user_id)} == {"from-web", "older, no channel"}


# --- what counts as waiting -------------------------------------------------------

async def test_only_this_users_live_items_count_newest_first(db, nudges_off):
    user_id = await add_user(db)
    other = await add_user(db, phone_number="+14155550999")
    await _add(db, user_id, "send_email", minutes=-1)                                # expired
    await _add(db, user_id, "create_event", status=PendingActionStatus.EXECUTED)    # done
    await _add(db, other, "send_email")                                             # someone else's
    await _add(db, user_id, "send_email", {"to": "first"})
    await _add(db, user_id, "send_email", {"to": "second"})
    assert [a.payload["to"] for a in await _live(db, user_id)] == ["second", "first"]


async def test_reminder_questions_count_only_with_the_nudges_plumbing(db, nudges_off):
    user_id = await add_user(db)
    await _add(db, user_id, "nudge_cancel", {"question": "Cancel it?"})
    await _add(db, user_id, "nudge_pending_create", {"awaiting": "timezone"})
    assert await _live(db, user_id) == []
    get_settings().feature_flags.nudges_plumbing_enabled = True
    assert [a.kind for a in await _live(db, user_id)] == ["nudge_cancel"]       # a time zone isn't a yes/no


# --- which one a yes or no acts on ----------------------------------------------

async def test_nothing_waiting_says_so(db, nudges_off):
    user_id = await add_user(db)
    assert "nothing waiting" in await _choose(db, user_id)


async def test_with_no_item_named_the_only_waiting_item_is_the_one(db, nudges_off):
    user_id = await add_user(db)
    await _add(db, user_id, "place_food_order", {"restaurant_name": "Meghana"})
    chosen = await _choose(db, user_id)
    assert isinstance(chosen, PendingAgentAction) and chosen.kind == "place_food_order"


async def test_two_drafts_of_the_same_kind_are_never_guessed_between(db, nudges_off):
    user_id = await add_user(db)
    await _add(db, user_id, "send_email", {"to": "ravi@x.test", "subject": "Rent"})
    await _add(db, user_id, "send_email", {"to": "asha@x.test", "subject": "Trip"})
    message = await _choose(db, user_id)
    assert isinstance(message, str) and "ravi@x.test" in message and "asha@x.test" in message
    ravi = next(a for a in await _live(db, user_id) if a.payload["to"] == "ravi@x.test")
    chosen = await _choose(db, user_id, pa.ref(ravi))
    assert isinstance(chosen, PendingAgentAction) and chosen.id == ravi.id


async def test_an_item_that_is_no_longer_waiting_is_not_acted_on(db, nudges_off):
    user_id = await add_user(db)
    await _add(db, user_id, "send_email", {"to": "a@x.test", "subject": "Hi"})
    message = await _choose(db, user_id, "deadbeef")
    assert isinstance(message, str) and "isn't waiting any more" in message and "a@x.test" in message


async def test_a_reminder_question_is_chosen_like_any_other_item(db, nudges_on):
    user_id = await add_user(db)
    await _add(db, user_id, "nudge_cancel", {"question": "Cancel gym?"})
    chosen = await _choose(db, user_id)
    assert isinstance(chosen, PendingAgentAction) and chosen.kind == "nudge_cancel"


def test_labels():
    assert pa.label_for("respond_event") == "invite reply"
    assert pa.label_for("nudge_cancel") == "reminder question"
    assert pa.label_for("mystery") == "pending item"
