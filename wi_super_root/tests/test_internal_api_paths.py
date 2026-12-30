"""The rest of internal_api.py: every exit of POST /internal/google-connected
(time-zone sync failing, no WhatsApp number, nothing to replay, the replay
itself failing) and account deletion end to end against a real Postgres -
both LangGraph threads (phone-keyed presignup and user-keyed agent) through
the real checkpointer, the user row and everything cascading from it. Neo4j
and Meta are faked; the routes are also called over HTTP to check the
service-token gate and the 400 on a bad id."""
import uuid
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.checkpoint.base import empty_checkpoint
from sqlalchemy import select

from wi_common.db.models import GoogleConnection, Problem, User
from wi_super_root import internal_api as api
from wi_super_root.agent.memory.chat import checkpoints as cp
from wi_super_root.tests._pg import TEST_URL, add_user, bound_database, needs_db
from wi_super_root.whatsapp.reply import AgentReply


@pytest.fixture
def connected(monkeypatch):
    state = SimpleNamespace(user=SimpleNamespace(phone_number="14155550100"), question="what's on tomorrow?",
                            texts=[], replay_error=None, synced=[])

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, model, key):
            return state.user

    async def sync(user_id):
        state.synced.append(user_id)
        raise RuntimeError("calendar unreachable")

    async def last_question(user_id):
        return state.question

    async def ainvoke(user_id, phone, question):
        if state.replay_error:
            raise state.replay_error
        return AgentReply.from_text("answer")

    state.connection = SimpleNamespace(status="ACTIVE", granted_scopes=["https://www.googleapis.com/auth/gmail.readonly"])

    async def newest(user_id):
        return state.connection

    monkeypatch.setattr(api, "current_connection", newest)
    monkeypatch.setattr(api, "sync_calendar_timezone", sync)
    monkeypatch.setattr(api.db_manager, "session", lambda: FakeSession())
    monkeypatch.setattr(api, "_last_human_message", last_question)
    monkeypatch.setattr(api, "ainvoke_agent", ainvoke)
    monkeypatch.setattr(api, "send_text_message", lambda to, body: state.texts.append(body) or "wamid")
    monkeypatch.setattr(api, "send_reply_buttons_message", lambda *a: "wamid")
    return state


async def _connected(uid=None):
    return await api.google_connected(api.GoogleConnectedRequest(user_id=str(uid or uuid.uuid4())))


async def test_a_failed_time_zone_sync_does_not_stop_the_notification(connected):
    assert await _connected() == {"notified": True, "replayed": True}
    assert len(connected.synced) == 1
    assert connected.texts == ["Google connected! I can read email.", "Let me get that for you...", "answer"]


@pytest.mark.parametrize("user", [None, SimpleNamespace(phone_number=None)])
async def test_an_account_without_whatsapp_is_not_notified(connected, user):
    connected.user = user
    assert await _connected() == {"notified": False}
    assert connected.texts == []


@pytest.mark.parametrize("connection", [None, SimpleNamespace(status="REAUTH_REQUIRED")])
async def test_disconnect_during_callback_never_claims_success(connected, connection):
    connected.connection = connection
    assert await _connected() == {"notified": False, "replayed": False}
    assert connected.texts == []


async def test_with_nothing_waiting_only_the_connected_message_is_sent(connected):
    connected.question = None
    assert await _connected() == {"notified": True, "replayed": False}
    assert connected.texts == ["Google connected! I can read email."]


async def test_a_failed_replay_is_reported_not_raised(connected):
    connected.replay_error = RuntimeError("model down")
    assert await _connected() == {"notified": True, "replayed": False}
    assert connected.texts == ["Google connected! I can read email.", "Let me get that for you..."]


async def test_the_question_to_replay_is_read_from_the_users_thread(monkeypatch):
    uid = uuid.uuid4()
    seen = []

    class Graph:
        async def aget_state(self, config):
            seen.append(config)
            return SimpleNamespace(values={"messages": [
                HumanMessage([{"type": "text", "text": "any mail from Sam?"}]),
                ToolMessage("button sent", name="get_recent_emails", tool_call_id="1",
                            artifact={"kind": "connect_prompt", "text": ""}),
            ]})

    monkeypatch.setattr(api, "get_agent_graph", lambda: Graph())
    assert await api._last_human_message(uid) == str([{"type": "text", "text": "any mail from Sam?"}])
    assert seen == [{"configurable": {"thread_id": str(uid)}}]

    class Empty:
        async def aget_state(self, config):
            return None

    monkeypatch.setattr(api, "get_agent_graph", lambda: Empty())
    assert await api._last_human_message(uid) is None


# --- HTTP surface ----------------------------------------------------------------------

@pytest.fixture
def client(monkeypatch):
    from wi_common.config import get_settings

    token = "test-service-token"
    monkeypatch.setattr(get_settings().security, "internal_service_token", token)
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app), {"X-Service-Token": token}


def test_internal_routes_need_the_service_token(client):
    http, _headers = client
    assert http.delete(f"/internal/users/{uuid.uuid4()}").status_code == 401


def test_a_malformed_user_id_is_a_400(client):
    http, headers = client
    response = http.delete("/internal/users/not-a-uuid", headers=headers)
    assert response.status_code == 400 and response.json() == {"detail": "invalid user_id"}


# --- deletion against the real database and checkpointer ------------------------------------

@pytest_asyncio.fixture
async def world(monkeypatch):
    async with bound_database(GoogleConnection, Problem) as db:   # Problem: web chats, deleted with the account
        monkeypatch.setattr(cp, "_psycopg_dsn", lambda: TEST_URL.replace("postgresql+asyncpg://", "postgresql://", 1))
        saver = await cp.init_checkpointer()
        deleted_graphs = []

        class Graph:
            async def delete_user(self, user_id):
                deleted_graphs.append(user_id)

        monkeypatch.setattr(api, "get_graph_service", lambda: Graph())
        try:
            yield SimpleNamespace(db=db, saver=saver, deleted_graphs=deleted_graphs)
        finally:
            await cp.close_checkpointer()


async def _thread(saver, thread_id):
    config = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
    await saver.aput(config, empty_checkpoint(), {}, {})


async def _has_thread(saver, thread_id):
    return await saver.aget_tuple({"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}) is not None


@needs_db
async def test_deleting_an_account_removes_both_threads_the_graph_and_the_user(world):
    user_id = await add_user(world.db, phone_number="+91 98765-43210")
    async with world.db.session() as session:
        session.add(GoogleConnection(user_id=user_id, google_subject_id="s", google_email="a@example.test",
                                     encrypted_refresh_token="e"))
    other = await add_user(world.db, phone_number="+14155550123")
    await _thread(world.saver, "919876543210")        # presignup thread, keyed by raw phone digits
    await _thread(world.saver, str(user_id))          # the agent's own thread
    await _thread(world.saver, "14155550123")         # someone else's - must survive
    await _thread(world.saver, str(other))

    result = await api.delete_account(str(user_id))

    assert result == {"status": "ok", "had_account": True}
    assert world.deleted_graphs == [user_id]
    assert not await _has_thread(world.saver, "919876543210")
    assert not await _has_thread(world.saver, str(user_id))
    assert await _has_thread(world.saver, "14155550123") and await _has_thread(world.saver, str(other))
    async with world.db.session() as session:
        assert await session.get(User, user_id) is None
        assert (await session.execute(select(GoogleConnection))).first() is None   # cascaded
        assert await session.get(User, other) is not None


@needs_db
async def test_deleting_by_phone_clears_a_presignup_thread_even_without_an_account(world):
    await _thread(world.saver, "+15550001111")
    result = await api.delete_account_by_phone("15550001111")
    assert result == {"status": "ok", "had_account": False}
    assert not await _has_thread(world.saver, "+15550001111")
    assert world.deleted_graphs == []


@needs_db
async def test_deleting_by_phone_finds_the_account_despite_formatting(world):
    user_id = await add_user(world.db, phone_number="+14155550123")
    result = await api.delete_account_by_phone("+1 (415) 555-0123")
    assert result == {"status": "ok", "had_account": True}
    assert world.deleted_graphs == [user_id]


@needs_db
async def test_a_graph_failure_leaves_the_user_row_for_a_retry(world, monkeypatch):
    user_id = await add_user(world.db)

    class Broken:
        async def delete_user(self, user_id):
            raise RuntimeError("neo4j down")

    monkeypatch.setattr(api, "get_graph_service", lambda: Broken())
    with pytest.raises(RuntimeError):
        await api.delete_account(str(user_id))
    async with world.db.session() as session:
        assert await session.get(User, user_id) is not None


@needs_db
async def test_deleting_an_unknown_user_id_is_a_no_op(world):
    assert await api.delete_account(str(uuid.uuid4())) == {"status": "ok", "had_account": False}


def test_the_checkpointer_must_be_initialised_first(monkeypatch):
    monkeypatch.setattr(cp, "_checkpointer", None)
    with pytest.raises(RuntimeError, match="init_checkpointer"):
        cp.get_checkpointer()


def test_the_checkpointer_dsn_drops_the_asyncpg_driver(monkeypatch):
    monkeypatch.setattr(cp, "get_data_access_settings", lambda: SimpleNamespace(
        database=SimpleNamespace(url="postgresql+asyncpg://u@h:5432/db")))
    assert cp._psycopg_dsn() == "postgresql://u@h:5432/db"


def test_every_internal_route_in_the_app_needs_the_service_token():
    """All /internal endpoints live in internal_api.py; a new one anywhere
    must still carry the service-token check."""
    from wi_common.security.service_auth import require_service_token
    from wi_super_root import server

    assert {r.path for r in api.router.routes} == {
        "/internal/agent/run", "/internal/google-connected", "/internal/expert-booked", "/internal/notify-users",
        "/internal/users/{user_id}", "/internal/users/by-phone/{phone_number}", "/internal/accounts/merge",
        "/internal/web/messages", "/internal/web/messages/{user_id}", "/internal/web/waiting/{user_id}", "/internal/web/replay",
        "/internal/experts/find-links", "/internal/experts/enrich", "/internal/experts/linkedin-guess",
        "/internal/web/chats/{user_id}", "/internal/web/chats/{user_id}/{chat_id}", "/internal/web/no-expert",
        "/internal/claude/find-expert", "/internal/claude/profile", "/internal/claude/save-profile",
    }
    routers = [getattr(r, "original_router", None) for r in server.app.routes]
    internal = [r for r in routers if r is not None and r.prefix == "/internal"]
    assert internal == [api.router]                     # one file, one router
    assert any(d.dependency is require_service_token for d in api.router.dependencies)
