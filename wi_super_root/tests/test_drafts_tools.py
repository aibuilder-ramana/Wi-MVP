"""confirm_pending / cancel_pending: one pair of tools for every draft. They
act on whatever resolve_pending finds, hand the real write to its domain,
and never raise."""
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from wi_common.db.models import PendingActionStatus
from wi_super_root.agent.tools.drafts import tools

USER = uuid.uuid4()
CONFIG = {"configurable": {"user_id": USER, "from_number": "910000000000"}}


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(found=None, executed=[], commits=0)

    async def resolve(_session, user_id, verb, check_expiry):
        state.asked = (user_id, verb, check_expiry)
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

    monkeypatch.setattr(tools, "resolve_pending", resolve)
    monkeypatch.setattr(tools.db_manager, "session", session)
    monkeypatch.setattr(tools, "EXECUTE", {k: executor(k) for k in tools.EXECUTE})
    monkeypatch.setattr(tools.swiggy_tool, "_not_enabled", lambda _config: False)
    return state


def _action(kind):
    return SimpleNamespace(kind=kind, payload={}, status=PendingActionStatus.PENDING)


@pytest.mark.parametrize("kind", list(tools.EXECUTE))
async def test_confirm_hands_each_kind_to_its_own_write(world, kind):
    world.found = _action(kind)
    assert await tools.confirm_pending.coroutine(config=CONFIG) == (f"did {kind}", None)
    assert world.executed == [(kind, USER)] and world.asked == (USER, "confirm", True)


@pytest.mark.parametrize("kind", list(tools.CANCELLED))
async def test_cancel_drops_each_kind_with_its_own_words(world, kind):
    world.found = _action(kind)
    assert await tools.cancel_pending.coroutine(config=CONFIG) == tools.CANCELLED[kind]
    assert world.found.status == PendingActionStatus.CANCELLED and world.commits == 1
    assert world.executed == [] and world.asked == (USER, "cancel", False)


def test_every_write_kind_can_be_confirmed_and_cancelled():
    from wi_super_root.agent.tools.drafts.pending import WRITE_KINDS
    assert set(tools.EXECUTE) == set(tools.CANCELLED) == set(WRITE_KINDS)


async def test_a_message_from_the_lookup_is_returned_and_nothing_happens(world):
    world.found = "You have more than one pending item right now - say which one (...) to confirm."
    assert (await tools.confirm_pending.coroutine(config=CONFIG))[0] == world.found
    assert await tools.cancel_pending.coroutine(config=CONFIG) == world.found
    assert world.executed == [] and world.commits == 0


async def test_a_food_order_needs_food_ordering_on_for_the_number(world, monkeypatch):
    monkeypatch.setattr(tools.swiggy_tool, "_not_enabled", lambda _config: True)
    world.found = _action("place_food_order")
    assert (await tools.confirm_pending.coroutine(config=CONFIG))[0] == "Food ordering isn't turned on for this number yet."
    assert world.executed == []


async def test_a_failure_is_an_ordinary_reply(world):
    world.found = RuntimeError("db down")
    assert await tools.confirm_pending.coroutine(config=CONFIG) == (tools.FAILED, None)
    assert await tools.cancel_pending.coroutine(config=CONFIG) == tools.FAILED
