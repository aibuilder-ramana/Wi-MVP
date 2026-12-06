"""waiting/drafts.py: the user's yes or no to any waiting item, carried out
in code. They act on the item pending.choose finds (the one the reply
router or a tapped button named), hand a draft to its domain's write and a
reminder question to wi_nudges, and never raise. Drafts are shown with
[Yes] [No] buttons that carry the item's id."""
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from wi_common.db.models import PendingActionStatus
from wi_nudges import NudgeReply, NudgeStatus
from wi_super_root.agent.tools.food import swiggy_tool
from wi_super_root.agent.tools.reminders.reminders_tool import REMINDER_ARTIFACT_KIND
from wi_super_root.agent.waiting import drafts as tools

USER = uuid.uuid4()
CONFIG = {"configurable": {"user_id": USER, "from_number": "910000000000", "inbound_message_id": "wamid.1"}}


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(found=None, executed=[], commits=0, answered=[])

    async def choose(_session, user_id, item, verb):
        state.asked = (user_id, item, verb)
        if isinstance(state.found, Exception):
            raise state.found
        return state.found

    class _Session:
        async def commit(self):
            state.commits += 1

    @asynccontextmanager
    async def session():
        yield _Session()

    def executor(kind):
        async def run(action, _session, user_id):
            state.executed.append((kind, user_id))
            return f"did {kind}", None
        return run

    async def answer_pending(user_id, from_number, wamid, pending_id, answer, **_k):
        state.answered.append((user_id, wamid, pending_id, answer))
        return NudgeReply(status=NudgeStatus.COMPLETED, text=f"reminder answered {answer}")

    monkeypatch.setattr(tools.pending, "choose", choose)

    async def claim(_session, action):      # the row lock needs Postgres (test_exactly_once_db.py)

        return action


    monkeypatch.setattr(tools.pending, "claim", claim)
    monkeypatch.setattr(tools.db_manager, "session", session)
    monkeypatch.setattr(tools, "_executors", lambda: {k: executor(k) for k in tools.CANCELLED})
    monkeypatch.setattr(swiggy_tool, "_not_enabled", lambda _config: False)
    monkeypatch.setattr(tools.nudges_service, "answer_pending", answer_pending)
    return state


def _action(kind):
    return SimpleNamespace(id=uuid.uuid4(), kind=kind, payload={}, status=PendingActionStatus.PENDING)


@pytest.mark.parametrize("kind", list(tools.CANCELLED))
async def test_confirm_hands_each_kind_to_its_own_write(world, kind):
    world.found = _action(kind)
    assert await tools.carry_out(config=CONFIG, item="abcd1234") == (f"did {kind}", None)
    assert world.executed == [(kind, USER)] and world.asked == (USER, "abcd1234", "confirm")


@pytest.mark.parametrize("kind", list(tools.CANCELLED))
async def test_cancel_drops_each_kind_with_its_own_words(world, kind):
    world.found = _action(kind)
    assert await tools.cancel(config=CONFIG) == (tools.CANCELLED[kind], None)
    assert world.found.status == PendingActionStatus.CANCELLED and world.commits == 1
    assert world.executed == [] and world.asked == (USER, "", "cancel")


def test_every_write_kind_can_be_confirmed_and_cancelled():
    from wi_super_root.agent.waiting.store import WRITE_KINDS
    assert set(tools._executors()) == set(tools.CANCELLED) == set(WRITE_KINDS)


async def test_a_reminder_question_is_answered_by_wi_nudges_and_sent_as_it_is(world):
    world.found = _action("nudge_cancel")
    text, artifact = await tools.carry_out(config=CONFIG, item="x", answer="2")
    assert text == "reminder answered 2" and artifact["kind"] == REMINDER_ARTIFACT_KIND
    assert world.answered == [(USER, "wamid.1", world.found.id, "2")]
    text, _ = await tools.cancel(config=CONFIG)
    assert text == "reminder answered n" and world.executed == []


async def test_a_draft_only_takes_yes_or_no(world):
    world.found = _action("send_email")
    text, _ = await tools.carry_out(config=CONFIG, answer="2")
    assert text == "That email draft only takes yes or no." and world.executed == []


async def test_a_message_from_the_lookup_is_returned_and_nothing_happens(world):
    world.found = "More than one thing is waiting - ask the user which one to confirm: ..."
    assert (await tools.carry_out(config=CONFIG))[0] == world.found
    assert (await tools.cancel(config=CONFIG))[0] == world.found
    assert world.executed == [] and world.commits == 0 and world.answered == []


async def test_a_food_order_needs_food_ordering_on_for_the_number(world, monkeypatch):
    monkeypatch.setattr(swiggy_tool, "_not_enabled", lambda _config: True)
    world.found = _action("place_food_order")
    assert (await tools.carry_out(config=CONFIG))[0] == "Food ordering isn't turned on for this number yet."
    assert world.executed == []


async def test_a_failure_is_an_ordinary_reply(world):
    world.found = RuntimeError("db down")
    assert await tools.carry_out(config=CONFIG) == (tools.FAILED, None)
    assert await tools.cancel(config=CONFIG) == (tools.FAILED, None)


def test_a_draft_is_shown_with_yes_and_no_buttons_for_that_item():
    item = SimpleNamespace(id=uuid.UUID("abcd1234-0000-0000-0000-000000000000"))
    text, artifact = tools.shown("Draft ready - send it?", item)
    assert text == artifact["text"] == "Draft ready - send it?" and artifact["kind"] == tools.DRAFT_ARTIFACT_KIND
    assert [(b["id"], b["title"]) for b in artifact["buttons"]] == [("oi:abcd1234:y", "Yes"), ("oi:abcd1234:n", "No")]


# --- how each draft ends, counted (wi.agent.draft.*) -----------------------------------------

@pytest.fixture
def counted(monkeypatch):
    outcomes, times = [], []
    monkeypatch.setattr(tools.telemetry.draft_outcome, "add", lambda n, attrs: outcomes.append((attrs["kind"], attrs["outcome"])))
    monkeypatch.setattr(tools.telemetry.draft_time_to_answer, "record", lambda s, attrs: times.append((attrs["answer"], s)))
    return SimpleNamespace(outcomes=outcomes, times=times)


async def test_a_yes_and_a_no_are_counted_with_how_long_the_user_took(world, counted):
    from datetime import UTC, datetime, timedelta
    world.found = SimpleNamespace(**vars(_action("create_event")), created_at=datetime.now(UTC) - timedelta(seconds=40))
    await tools.carry_out(CONFIG)
    world.found = SimpleNamespace(**vars(_action("send_email")), created_at=datetime.now(UTC) - timedelta(seconds=5))
    await tools.cancel(CONFIG)
    assert counted.outcomes == [("create_event", "confirmed"), ("send_email", "cancelled")]
    assert [a for a, _ in counted.times] == ["confirmed", "cancelled"] and 39 <= counted.times[0][1] <= 45


async def test_a_yes_to_something_already_settled_is_counted_late(world, counted, monkeypatch):
    world.found = _action("create_event")

    async def nothing(_session, action):
        return None

    monkeypatch.setattr(tools.pending, "claim", nothing)
    text, _ = await tools.carry_out(CONFIG)
    assert text == tools.ALREADY_SETTLED and counted.outcomes == [("create_event", "late")] and counted.times == []
