"""POST /internal/google-connected replays the user's last question after
Google connects. ainvoke_agent returns an AgentReply, so the replay must go
through send_agent_reply - passing the object to send_text_message raised
"Object of type AgentReply is not JSON serializable" and the answer was lost."""
import uuid
from types import SimpleNamespace

import pytest

from wi_super_root.agent.channel import internal_api as api
from wi_super_root.agent.reply import AgentReply, OutboundMessage

pytestmark = pytest.mark.asyncio


@pytest.fixture
def replay(monkeypatch):
    sent = SimpleNamespace(texts=[], buttons=[], reply=AgentReply([OutboundMessage("Here is your answer.")]))
    user = SimpleNamespace(phone_number="14155550100")

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, model, key):
            return user

    async def last_question(user_id):
        return "what's on my calendar tomorrow?"

    async def ainvoke(user_id, phone, question):
        return sent.reply

    monkeypatch.setattr(api.db_manager, "session", lambda: FakeSession())
    monkeypatch.setattr(api, "_last_human_message", last_question)
    monkeypatch.setattr(api, "ainvoke_agent", ainvoke)
    monkeypatch.setattr(api, "send_text_message", lambda to, body: sent.texts.append(body) or "wamid.x")
    monkeypatch.setattr(api, "send_reply_buttons_message",
                        lambda to, body, buttons: sent.buttons.append((body, buttons)) or "wamid.b")
    return sent


async def test_the_replayed_answer_is_sent_as_text(replay):
    result = await api.google_connected(api.GoogleConnectedRequest(user_id=str(uuid.uuid4())))
    assert result == {"notified": True, "replayed": True}
    assert replay.texts[-1] == "Here is your answer."
    assert all(isinstance(t, str) for t in replay.texts)


async def test_a_replayed_answer_with_buttons_goes_out_as_one_interactive_message(replay):
    replay.reply = AgentReply([OutboundMessage("Set?", [{"id": "nudge:cf:abc:y", "title": "Yes"}])])
    result = await api.google_connected(api.GoogleConnectedRequest(user_id=str(uuid.uuid4())))
    assert result["replayed"] is True
    assert replay.buttons == [("Set?", [{"id": "nudge:cf:abc:y", "title": "Yes"}])]
    assert "Set?" not in replay.texts
