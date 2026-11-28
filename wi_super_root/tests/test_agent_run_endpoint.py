"""POST /internal/agent/run: a scheduled task coming due runs the agent with
the task's text, as if the user had just sent it, and sends the answer."""
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from wi_super_root.internal_api import tasks as internal_api


@pytest.fixture
def stubs(monkeypatch):
    state = SimpleNamespace(user=SimpleNamespace(phone_number="+918307952536"), asked=[], sent=[])

    class _Session:
        async def get(self, model, key):
            return state.user

    @asynccontextmanager
    async def session():
        yield _Session()

    async def ainvoke_agent(user_id, phone, text):
        state.asked.append((user_id, phone, text))
        return "REPLY"

    async def send_agent_reply(send_text, send_buttons, phone, reply):
        state.sent.append((phone, reply))

    monkeypatch.setattr(internal_api, "db_manager", SimpleNamespace(session=session))
    monkeypatch.setattr(internal_api, "ainvoke_agent", ainvoke_agent)
    monkeypatch.setattr(internal_api, "send_agent_reply", send_agent_reply)
    return state


async def test_the_task_runs_as_a_message_and_the_answer_is_sent(stubs):
    user_id = uuid.uuid4()
    body = internal_api.AgentRunRequest(user_id=str(user_id), prompt="tell me what needs my attention", run_id="r1")
    assert await internal_api.run_agent_task(body) == {"status": "sent", "run_id": "r1"}
    [(uid, phone, text)] = stubs.asked
    assert uid == user_id and phone == "+918307952536"
    assert text.startswith("[Scheduled task") and text.endswith("tell me what needs my attention")
    assert "only draft it so the user can confirm" in text
    assert stubs.sent == [("+918307952536", "REPLY")]


async def test_no_whatsapp_number_is_refused_without_running(stubs):
    stubs.user = SimpleNamespace(phone_number=None)
    body = internal_api.AgentRunRequest(user_id=str(uuid.uuid4()), prompt="x", run_id="r2")
    with pytest.raises(HTTPException) as err:
        await internal_api.run_agent_task(body)
    assert err.value.status_code == 404 and stubs.asked == []


def test_the_endpoint_needs_the_service_token():
    assert any(getattr(d.dependency, "__name__", "") == "require_service_token" for d in internal_api.router.dependencies)
