"""WhatsApp is one conversation and the website has many chats, each its own
(agent/memory/chat/threads.py); what Wi knows about the person stays shared."""
import uuid
from types import SimpleNamespace

from wi_super_root.agent.memory.chat import retention, threads
from wi_super_root.whatsapp import turns
from wi_super_root.whatsapp.reply import AgentReply, OutboundMessage

USER = uuid.UUID("11111111-2222-3333-4444-555555555555")
CHAT = uuid.UUID("99999999-8888-7777-6666-555555555555")


def test_whatsapp_keeps_the_accounts_thread_and_each_web_chat_has_its_own():
    assert threads.thread_id_for(USER) == str(USER)                       # outside a turn: WhatsApp
    with threads.on_channel(threads.WEB, CHAT):
        assert threads.thread_id_for(USER) == f"web-{CHAT}"
        assert threads.current_web_chat() == CHAT
    with threads.on_channel(threads.WEB, uuid.UUID(int=7)):
        assert threads.thread_id_for(USER) == f"web-{uuid.UUID(int=7)}"
    assert threads.thread_id_for(USER) == str(USER) and threads.current_web_chat() is None


def test_web_chat_threads_are_recognised_and_compacted_not_deleted():
    assert threads.web_chat_of(f"web-{CHAT}") == CHAT and threads.web_chat_of(str(USER)) is None
    assert threads.whatsapp_account_of(str(USER)) == USER and threads.whatsapp_account_of(f"web-{CHAT}") is None
    assert retention._is_account_thread(f"web-{CHAT}") and retention._is_account_thread(str(USER))
    assert not retention._is_account_thread("whatsapp:+1415") and not retention._is_account_thread("web-nope")


async def test_a_website_turn_reads_and_writes_its_chats_thread_only(monkeypatch):
    seen = []

    async def run_agent(turn, user, flags, outcome):
        seen.append(threads.thread_id_for(user.id))
        outcome.agent_reply = AgentReply([OutboundMessage("ok")])

    async def record(*_a, **_k):
        return None

    flags = SimpleNamespace(agent_enabled_for=lambda number: True)
    monkeypatch.setattr(turns, "get_data_access_settings", lambda: SimpleNamespace(feature_flags=flags))
    monkeypatch.setattr(turns, "get_agent_settings",
                        lambda: SimpleNamespace(agent=SimpleNamespace(turn_timeout_seconds=1.0)))
    monkeypatch.setattr(turns, "_run_agent", run_agent)
    monkeypatch.setattr(turns, "_record_agent_event", record)
    await turns.answer_on_web(SimpleNamespace(id=USER, phone_number="+14155550100", preferences={}), "hi", CHAT)
    assert seen == [f"web-{CHAT}"]
    assert threads.thread_id_for(USER) == str(USER)                       # back to WhatsApp after the turn


async def test_a_web_chat_thread_is_compacted_for_its_owner_and_a_gone_chat_is_deleted(monkeypatch):
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    old = now - timedelta(days=60)
    gone = uuid.uuid4()
    compacted, deleted = [], []

    async def all_threads():
        return [(f"web-{CHAT}", old), (f"web-{gone}", old)]

    async def owner(chat_id):
        return USER if chat_id == CHAT else None

    async def compact(user_id, at, thread_id=None):
        compacted.append((user_id, thread_id))
        return "compacted"

    class Checkpointer:
        async def adelete_thread(self, thread_id):
            deleted.append(thread_id)

    monkeypatch.setattr(retention, "_threads", all_threads)
    monkeypatch.setattr(retention, "_web_chat_owner", owner)
    monkeypatch.setattr(retention, "compact_thread", compact)
    monkeypatch.setattr(retention, "get_checkpointer", lambda: Checkpointer())
    outcomes = await retention._sweep_threads(now)
    assert compacted == [(USER, f"web-{CHAT}")] and deleted == [f"web-{gone}"]
    assert outcomes == {"compacted": 1, "deleted": 1}


async def test_merging_reads_the_whatsapp_conversation(monkeypatch):
    """accounts.merge folds the WhatsApp conversation; web chats move with their rows."""
    from wi_super_root import accounts
    from wi_super_root.agent import graph as agent_graph

    read = []

    async def load_thread(_graph, thread_id):
        read.append(thread_id)
        return []

    monkeypatch.setattr(accounts.memory_context, "load_thread", load_thread)
    monkeypatch.setattr(agent_graph, "get_agent_graph", lambda *a: object())
    await accounts._thread_words(USER)
    assert read == [str(USER)]



async def test_a_connect_prompt_asked_for_on_the_web_stays_in_the_web_chat(monkeypatch):
    """LinkedIn / Google not connected: on the website the prompt is the web
    reply, never a WhatsApp message (owner, 2026-12-15)."""
    from langchain_core.messages import ToolMessage

    from wi_super_root.agent.connections import google, linkedin, linkedin_tool

    sent = []

    class Client:
        def send_template(self, *args):
            sent.append("template")

        def send_cta_url_button(self, *args):
            sent.append("button")
            return "wamid"

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, model, key):
            return SimpleNamespace(phone_number="+14155550100")

    async def nothing_stored(user_id):
        return None

    async def link(user_id):
        return "https://beta.getwi.app/connect/x"

    for module in (linkedin, google):
        monkeypatch.setattr(module, "_whatsapp_client", Client())
        monkeypatch.setattr(module.db_manager, "session", lambda: Session())
    monkeypatch.setattr(google, "build_connect_link", link)
    monkeypatch.setattr(linkedin_tool, "get_stored_linkedin_context", nothing_stored)

    with threads.on_channel(threads.WEB, CHAT):
        assert await linkedin.send_linkedin_connect_prompt(USER) is None
        assert await google.send_connect_prompt(USER) is None
        reply = await linkedin_tool.career_context.ainvoke(
            {"type": "tool_call", "id": "1", "name": "career_context", "args": {}},
            config={"configurable": {"user_id": USER}})
    assert sent == []
    # A career question with no LinkedIn on file is answered (2026-12-18), never a connect prompt.
    assert isinstance(reply, ToolMessage) and reply.content == linkedin_tool.NO_LINKEDIN_NOTE

    assert await google.send_connect_prompt(USER) is not None             # outside a turn: WhatsApp
    assert sent == ["button"]


async def test_on_the_website_a_missing_google_connection_is_a_connect_button(monkeypatch):
    """Owner, 2026-12-15: not the WhatsApp token link - the site's own Connect Google."""
    from langchain_core.messages import HumanMessage, ToolMessage

    from wi_super_root.agent import graph
    from wi_super_root.agent.connections import google

    async def never(user_id):
        raise AssertionError("no WhatsApp link or message on the website")

    monkeypatch.setattr(google, "build_connect_link", never)
    monkeypatch.setattr(google, "send_connect_prompt", never)
    with threads.on_channel(threads.WEB, CHAT):
        content, artifact = await google.not_connected_message(USER, None)
        _, again = await google.not_connected_message(USER, SimpleNamespace(id="c", granted_scopes=["https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/calendar.events"]))
    assert "http" not in content
    assert artifact["buttons"] == [{"id": "connect:google", "title": "Connect Google", "url": "/connect/google"}]
    assert again["buttons"][0]["title"] == "Reconnect Google"
    # The button keeps its page all the way to the web reply.
    reply = graph.reply_from_result({"messages": [
        HumanMessage("read my email"), ToolMessage(content, tool_call_id="t", name="gmail", artifact=artifact)]})
    assert reply.messages[0].buttons == [{"id": "connect:google", "title": "Connect Google", "url": "/connect/google"}]
