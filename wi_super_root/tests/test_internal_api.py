"""POST /internal/google-connected replays the user's last question after
Google connects. ainvoke_agent returns an AgentReply, so the replay must go
through send_agent_reply - passing the object to send_text_message raised
"Object of type AgentReply is not JSON serializable" and the answer was lost."""
import uuid
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_super_root import internal_api as api
from wi_super_root.whatsapp.reply import AgentReply, OutboundMessage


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
    async def newest(user_id):
        return sent.connection

    sent.connection = SimpleNamespace(granted_scopes=[
        "https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/calendar.events"])
    monkeypatch.setattr(api, "newest_connection", newest)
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


async def test_a_grant_missing_a_box_says_so_instead_of_youre_connected(replay, monkeypatch):
    """Live 2026-12-29: "You're connected!" and then, on the next ask, Connect Google again."""
    replay.connection = SimpleNamespace(granted_scopes=["https://www.googleapis.com/auth/gmail.send"])
    prompts = []

    async def prompt(user_id, text):
        prompts.append(text)
        return "sent"

    monkeypatch.setattr(api, "send_connect_prompt", prompt)
    result = await api.google_connected(api.GoogleConnectedRequest(user_id=str(uuid.uuid4())))
    assert result == {"notified": True, "replayed": False}
    assert prompts == [api.MISSING_PERMISSION]
    assert api.CONNECTED_MESSAGE not in replay.texts


# ------------------------------------------- which question, if any, is replayed

def _connect_prompt(tool="calendar_lookup", kind="connect_prompt"):
    return ToolMessage(content="I just sent you a button", name=tool, tool_call_id="c1", artifact={"kind": kind, "text": ""})


def test_a_question_that_ended_in_the_connect_prompt_is_replayed():
    messages = [HumanMessage("what's on my calendar tomorrow?"), AIMessage("", tool_calls=[]), _connect_prompt()]
    assert api.question_awaiting_connection(messages) == "what's on my calendar tomorrow?"


def test_a_question_that_was_already_answered_is_not_replayed():
    """2026-11-08: 'tell me about papikondalu' was answered, then Gmail was connected from the
    website and the same question was answered a second time."""
    messages = [HumanMessage("Hi Wi"), AIMessage("Hello!"),
                HumanMessage("tell me about papikondalu"), AIMessage("Papikondalu is a scenic area...")]
    assert api.question_awaiting_connection(messages) is None


def test_an_answered_question_after_an_older_connect_prompt_is_not_replayed():
    messages = [HumanMessage("any emails from Sam?"), _connect_prompt(),
                HumanMessage("tell me about papikondalu"), AIMessage("Papikondalu is...")]
    assert api.question_awaiting_connection(messages) is None


def test_an_explicit_connect_request_is_not_replayed():
    messages = [HumanMessage("connect my google"), _connect_prompt(tool="connect_account")]
    assert api.question_awaiting_connection(messages) is None


def test_a_tool_result_that_is_not_a_connect_prompt_is_not_replayed():
    messages = [HumanMessage("remind me to call Mom"),
                ToolMessage(content="Set", name="manage_reminders", tool_call_id="c2", artifact={"kind": "nudge"})]
    assert api.question_awaiting_connection(messages) is None


def test_an_empty_or_new_thread_has_nothing_to_replay():
    assert api.question_awaiting_connection([]) is None
    assert api.question_awaiting_connection([HumanMessage("hi")]) is None
