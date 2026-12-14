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
