"""The website and WhatsApp are two conversations (agent/memory/chat/threads.py);
what Wi knows about the person stays shared."""
import uuid
from types import SimpleNamespace

from wi_super_root.agent.memory.chat import retention, threads
from wi_super_root.whatsapp import turns
from wi_super_root.whatsapp.reply import AgentReply, OutboundMessage

USER = uuid.UUID("11111111-2222-3333-4444-555555555555")


def test_each_channel_has_its_thread_and_whatsapp_keeps_the_old_one():
    assert threads.thread_id_for(USER) == str(USER)                      # outside a turn: WhatsApp
    assert threads.thread_id_for(USER, threads.WEB) == f"web-{USER}"
    with threads.on_channel(threads.WEB):
        assert threads.thread_id_for(USER) == f"web-{USER}"
        assert threads.thread_id_for(USER, threads.WHATSAPP) == str(USER)
    assert threads.thread_id_for(USER) == str(USER)
    assert threads.all_threads(USER) == (str(USER), f"web-{USER}")


def test_both_threads_belong_to_the_account_and_are_compacted_not_deleted():
    assert threads.account_of(str(USER)) == USER and threads.account_of(f"web-{USER}") == USER
    assert threads.account_of("+14155550100") is None and threads.account_of("web-nope") is None
    assert retention._is_account_thread(f"web-{USER}") and not retention._is_account_thread("whatsapp:+1415")


async def test_a_website_turn_reads_and_writes_the_web_thread_only(monkeypatch):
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
    await turns.answer_on_web(SimpleNamespace(id=USER, phone_number="+14155550100", preferences={}), "hi")
    assert seen == [f"web-{USER}"]
    assert threads.thread_id_for(USER) == str(USER)                      # back to WhatsApp after the turn


async def test_account_deletion_removes_both_conversations(monkeypatch):
    from wi_super_root import internal_api

    deleted = []

    class Checkpointer:
        async def adelete_thread(self, thread_id):
            deleted.append(thread_id)

    class Graph:
        async def delete_user(self, user_id):
            return None

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def execute(self, *_a, **_k):
            return None

        async def commit(self):
            return None

    async def no_presignup(*_a, **_k):
        return None

    monkeypatch.setattr(internal_api, "get_checkpointer", lambda: Checkpointer())
    monkeypatch.setattr(internal_api, "get_graph_service", lambda: Graph())
    monkeypatch.setattr(internal_api.db_manager, "session", lambda: Session())
    monkeypatch.setattr(internal_api, "_delete_presignup_thread", no_presignup)
    await internal_api.delete_account_everywhere(SimpleNamespace(id=USER, phone_number=None), None)
    assert deleted == [str(USER), f"web-{USER}"]


async def test_merging_reads_each_channels_conversation(monkeypatch):
    """accounts.merge folds WhatsApp into WhatsApp and the website into the
    website: its _thread_words reads the thread of the channel it runs on."""
    from wi_super_root import accounts
    from wi_super_root.agent import graph as agent_graph

    read = []

    async def load_thread(_graph, thread_id):
        read.append(thread_id)
        return []

    monkeypatch.setattr(accounts.memory_context, "load_thread", load_thread)
    monkeypatch.setattr(agent_graph, "get_agent_graph", lambda *a: object())
    await accounts._thread_words(USER)
    with threads.on_channel(threads.WEB):
        await accounts._thread_words(USER)
    assert read == [str(USER), f"web-{USER}"]
