"""What Wi remembers about a user (docs/MEMORY_DESIGN.md, phase P1):
agent/memory/store.py, agent/memory/shape.py, the remember / forget tools,
the prompt and about_me."""
import json
import uuid

import pytest
import pytest_asyncio
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import select

from wi_common.db.models import PendingActionStatus, PendingAgentAction, UserMemory
from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.memory import shape, store
from wi_super_root.agent.tools import BASE_TOOLS
from wi_super_root.agent.tools.drafts import pending
from wi_super_root.agent.tools.drafts import tools as drafts_tools
from wi_super_root.agent.tools.user import about_me_tool, memory_tool
from wi_super_root.tests._pg import add_user, bound_database, needs_db


def _shaped(**fields):
    base = {"reason": "ok", "kind": "profile", "text": "Vegetarian", "key": "diet", "importance": 6, "triggers": []}
    return json.dumps({**base, **fields})


# --- shaping: what may be saved ---------------------------------------------------

def test_a_refusal_saves_nothing_and_keeps_only_the_reason():
    for reason in ("not_said_by_user", "sensitive", "location", "timezone", "nothing_to_remember"):
        result = shape.parse_shape(_shaped(reason=reason))
        assert not result.ok and result.reason == reason and result.text == ""
    assert shape.parse_shape(_shaped(reason="made up")).reason == "nothing_to_remember"


def test_a_memory_is_cut_to_size_and_its_key_normalised():
    result = shape.parse_shape(_shaped(text="x" * 400, key=" Diet ", triggers=["food", " ", "dinner"] * 3))
    assert result.ok and len(result.text) == shape.MAX_TEXT and result.key == "diet"
    assert result.triggers == ("food", "dinner")


async def test_no_users_words_means_nothing_is_saved_and_no_model_is_called(monkeypatch):
    def no_model(*_a, **_k):
        raise AssertionError("no model call without the user's own words")

    monkeypatch.setattr(shape, "fast_client", no_model)
    result = await shape.shape("they like jazz", "", [], user_id=uuid.uuid4())
    assert result.reason == "not_said_by_user"


def test_the_memory_comes_from_the_users_latest_message_not_from_tool_results():
    state = {"messages": [
        HumanMessage("[Pending-action classifier: CONFIRM] remember that I'm vegetarian"),
        AIMessage("noted"),
    ]}
    assert memory_tool.users_words(state) == "remember that I'm vegetarian"
    scheduled = {"messages": [HumanMessage("[Scheduled task the user set up earlier - do it now] x")]}
    assert memory_tool.users_words(scheduled) == ""


def test_forget_picks_only_numbers_that_exist():
    memories = [UserMemory(text="a"), UserMemory(text="b"), UserMemory(text="c")]
    picked = shape.parse_matching(json.dumps({"numbers": [3, 1, 3, 9, 0, "2"]}), memories)
    assert [m.text for m in picked] == ["a", "c"]


# --- the prompt ----------------------------------------------------------------------

def test_the_prompt_carries_the_memories_and_says_when_there_are_more():
    recall = store.Recall(always=("Replies in Hindi",), facts=("Daughter Anya is 7",), has_more=True)
    section = graph_module.remembered(recall)
    assert "- Replies in Hindi\n- Daughter Anya is 7" in section and "call about_me" in section
    assert graph_module.remembered(store.Recall()) == ""
    prompt = graph_module._prompt_with_date(False)
    sent = prompt({"messages": [HumanMessage("hi")], "timezone": None, "profile": "", "memory": section})
    assert "Replies in Hindi" in sent[0].content


def test_remember_and_forget_are_tools_and_forget_waits_for_a_yes():
    names = {t.name for t in BASE_TOOLS}
    assert {"remember", "forget"} <= names
    assert memory_tool.FORGET_KIND in pending.WRITE_KINDS
    assert memory_tool.FORGET_KIND in drafts_tools.EXECUTE and memory_tool.FORGET_KIND in drafts_tools.CANCELLED


def test_about_me_lists_every_memory_by_kind():
    memories = [UserMemory(kind="fact", text="Anniversary is 3 March"), UserMemory(kind="directive", text="Reply in Hindi")]
    lines = about_me_tool.describe_memories(memories)
    assert lines[1:] == ["  How they want Wi to behave:", "    - Reply in Hindi",
                         "  Things they told Wi:", "    - Anniversary is 3 March"]
    assert about_me_tool.describe_memories([]) == ["What they asked Wi to remember: nothing yet"]


# --- the store (real Postgres) ---------------------------------------------------

@pytest_asyncio.fixture
async def db():
    async with bound_database(UserMemory, PendingAgentAction) as manager:
        yield manager


async def _save(db, user_id, **fields):
    async with db.session() as session:
        saved = await store.save(session, user_id, **fields)
        await session.commit()
    return saved


@needs_db
async def test_profile_and_directives_always_and_only_matching_facts(db):
    user_id = await add_user(db)
    await _save(db, user_id, kind="directive", text_="Reply in Hindi", key="language", importance=8)
    await _save(db, user_id, kind="profile", text_="Vegetarian", key="diet")
    await _save(db, user_id, kind="fact", text_="Daughter Anya goes to school in Koramangala", key="person:anya",
                triggers=["school", "Anya"])
    await _save(db, user_id, kind="fact", text_="Wedding anniversary is 3 March", key="anniversary")

    recall = await store.recall(user_id, "which schools have good sports programmes?")
    assert recall.always == ("Vegetarian", "Reply in Hindi")
    assert recall.facts == ("Daughter Anya goes to school in Koramangala",) and recall.has_more
    assert (await store.recall(user_id, "hello")).facts == ()
    async with db.session() as session:
        anya = (await session.execute(select(UserMemory).where(UserMemory.key == "person:anya"))).scalar_one()
    assert anya.recall_count == 1 and anya.last_recalled_at is not None


@needs_db
async def test_a_memory_with_the_same_key_replaces_the_old_one_which_stays_as_history(db):
    user_id = await add_user(db)
    first = await _save(db, user_id, kind="profile", text_="Lives on a vegan diet", key="diet")
    second = await _save(db, user_id, kind="profile", text_="Vegetarian, eats eggs", key="diet")
    assert second.replaced == ["Lives on a vegan diet"]
    async with db.session() as session:
        assert [m.text for m in await store.active(session, user_id)] == ["Vegetarian, eats eggs"]
        old = await session.get(UserMemory, first.memory.id)
    assert old.valid_to is not None and old.superseded_by == second.memory.id


@needs_db
async def test_forget_deletes_the_memory_and_its_history_and_only_this_users(db):
    user_id = await add_user(db)
    someone_else = await add_user(db, phone_number="+14155550999")
    await _save(db, user_id, kind="profile", text_="Vegan", key="diet")
    current = await _save(db, user_id, kind="profile", text_="Vegetarian", key="diet")
    kept = await _save(db, user_id, kind="fact", text_="Anniversary is 3 March", key="anniversary")
    theirs = await _save(db, someone_else, kind="profile", text_="Vegetarian", key="diet")
    async with db.session() as session:
        assert await store.forget(session, user_id, [current.memory.id, theirs.memory.id]) == 1
        await session.commit()
        left = (await session.execute(select(UserMemory.text, UserMemory.user_id))).all()
    assert sorted(left) == sorted([("Anniversary is 3 March", user_id), ("Vegetarian", someone_else)])
    assert kept.memory.id


@needs_db
async def test_past_the_cap_the_least_useful_memory_retires(db, monkeypatch):
    monkeypatch.setattr(store, "MAX_FACTS", 2)
    user_id = await add_user(db)
    await _save(db, user_id, kind="fact", text_="small detail", key="a", importance=2)
    await _save(db, user_id, kind="fact", text_="important", key="b", importance=9)
    await _save(db, user_id, kind="fact", text_="everyday", key="c", importance=5)
    async with db.session() as session:
        assert {m.text for m in await store.active(session, user_id)} == {"important", "everyday"}


@needs_db
async def test_forget_waits_for_a_yes_then_confirm_pending_deletes(db, monkeypatch):
    user_id = await add_user(db)
    await _save(db, user_id, kind="profile", text_="Vegetarian", key="diet")
    await _save(db, user_id, kind="fact", text_="Anniversary is 3 March", key="anniversary")

    async def pick_first(_request, memories, *, user_id):
        return memories[:1]

    monkeypatch.setattr(memory_tool.memory_shape, "matching", pick_first)
    config = {"configurable": {"user_id": user_id}}
    reply = await memory_tool.forget.ainvoke({"what": "that I'm vegetarian"}, config=config)
    assert "Vegetarian" in reply and "Reply yes" in reply
    async with db.session() as session:
        assert len(await store.active(session, user_id)) == 2              # nothing gone before the yes

    reply, _ = await drafts_tools.confirm_pending.coroutine(config=config)
    assert reply == "Done - I've forgotten that."
    async with db.session() as session:
        assert [m.text for m in await store.active(session, user_id)] == ["Anniversary is 3 March"]
        action = (await session.execute(select(PendingAgentAction))).scalar_one()
    assert action.status == PendingActionStatus.EXECUTED


@needs_db
async def test_remember_saves_what_the_user_said(db, monkeypatch):
    user_id = await add_user(db)

    async def shaped(what, words, existing, *, user_id):
        assert words == "remember that I'm vegetarian" and existing == []
        return shape.Shaped("ok", "profile", "Vegetarian", "diet", 6, ("dinner",))

    monkeypatch.setattr(memory_tool.memory_shape, "shape", shaped)
    tool_call = {"name": "remember", "args": {"what": "vegetarian"}, "id": "c1", "type": "tool_call"}
    state = {"messages": [HumanMessage("remember that I'm vegetarian")]}
    result = await memory_tool.remember.ainvoke({**tool_call, "args": {**tool_call["args"], "state": state}},
                                                 config={"configurable": {"user_id": user_id}})
    assert result.content == 'I\'ll remember: "Vegetarian".'
    async with db.session() as session:
        assert [(m.kind, m.text, m.triggers) for m in await store.active(session, user_id)] == [
            ("profile", "Vegetarian", "dinner")]


@pytest.mark.parametrize("reason", ["not_said_by_user", "sensitive", "location"])
async def test_a_refused_memory_says_why(monkeypatch, reason):
    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

    async def nothing(*_a, **_k):
        return []

    async def refused(*_a, **_k):
        return shape.Shaped(reason)

    monkeypatch.setattr(memory_tool.db_manager, "session", Session)
    monkeypatch.setattr(memory_tool.memory_store, "active", nothing)
    monkeypatch.setattr(memory_tool.memory_shape, "shape", refused)
    call = {"name": "remember", "id": "c1", "type": "tool_call",
            "args": {"what": "x", "state": {"messages": [HumanMessage("x")]}}}
    result = await memory_tool.remember.ainvoke(call, config={"configurable": {"user_id": uuid.uuid4()}})
    assert result.content == memory_tool.REFUSED[reason]
