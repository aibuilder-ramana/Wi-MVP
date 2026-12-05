"""Preferences (preferences.md) and memory (memory.md) - docs/MEMORY_DESIGN.md
phase P1: agent/memory/preferences.py, memory.py and shape.py, the
remember / forget tools, the prompt and about_me."""
import json
import uuid

import pytest
import pytest_asyncio
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import select

from wi_common.db.models import PendingActionStatus, PendingAgentAction, UserMemory, UserPreference
from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.memory import memory as user_memory
from wi_super_root.agent.memory import preferences as user_preferences
from wi_super_root.agent.memory import shape
from wi_super_root.agent.tools import BASE_TOOLS
from wi_super_root.agent.tools.drafts import pending
from wi_super_root.agent.tools.drafts import tools as drafts_tools
from wi_super_root.agent.tools.user import about_me_tool, memory_tool
from wi_super_root.tests._pg import add_user, bound_database, needs_db


def _shaped(**fields):
    base = {"reason": "ok", "place": "preference", "text": "Vegetarian", "key": "diet", "importance": 6,
            "triggers": []}
    return json.dumps({**base, **fields})


# --- shaping: what may be saved, and where ---------------------------------------

def test_a_refusal_saves_nothing_and_keeps_only_the_reason():
    for reason in ("not_said_by_user", "sensitive", "location", "timezone", "nothing_to_remember"):
        result = shape.parse_shape(_shaped(reason=reason))
        assert not result.ok and result.reason == reason and result.text == ""
    assert shape.parse_shape(_shaped(reason="made up")).reason == "nothing_to_remember"


def test_it_is_cut_to_size_and_its_key_normalised():
    result = shape.parse_shape(_shaped(place="memory", text="x" * 400, key=" Person:Anya ",
                                       triggers=["school", " ", "Anya"] * 3))
    assert result.ok and len(result.text) == shape.MAX_TEXT and result.key == "person:anya"
    assert result.triggers == ("school", "Anya")


def test_a_preference_needs_a_key_and_has_no_triggers():
    assert shape.parse_shape(_shaped(triggers=["food"])).triggers == ()
    assert not shape.parse_shape(_shaped(key="")).ok
    assert shape.parse_shape(_shaped(place="memory", key="")).ok        # a memory may have none
    assert shape.parse_shape(_shaped(place="somewhere")).place == "memory"


async def test_no_users_words_means_nothing_is_saved_and_no_model_is_called(monkeypatch):
    def no_model(*_a, **_k):
        raise AssertionError("no model call without the user's own words")

    monkeypatch.setattr(shape, "fast_client", no_model)
    result = await shape.shape("they like jazz", "", [], user_id=uuid.uuid4())
    assert result.reason == "not_said_by_user"


def test_what_is_saved_comes_from_the_users_latest_message():
    state = {"messages": [
        HumanMessage("[Pending-action classifier: CONFIRM] remember that I'm vegetarian"),
        AIMessage("noted"),
    ]}
    assert memory_tool.users_words(state) == "remember that I'm vegetarian"
    scheduled = {"messages": [HumanMessage("[Scheduled task the user set up earlier - do it now] x")]}
    assert memory_tool.users_words(scheduled) == ""


def test_forget_picks_only_numbers_that_exist():
    items = [UserPreference(text="a"), UserMemory(text="b"), UserMemory(text="c")]
    picked = shape.parse_matching(json.dumps({"numbers": [3, 1, 3, 9, 0, "2"]}), items)
    assert [m.text for m in picked] == ["a", "c"]


# --- the prompt: soul, identity, preferences, memory -----------------------------

def test_preferences_always_and_memories_only_when_they_match():
    prefs = user_preferences.prompt_section(("Reply in Hindi",))
    memories = user_memory.prompt_section(user_memory.Recall(("Daughter Anya is 7",), has_more=True))
    assert "- Reply in Hindi\nFollow these in every reply" in prefs
    assert "- Daughter Anya is 7" in memories and "call about_me" in memories
    assert user_preferences.prompt_section(()) == "" and user_memory.prompt_section(user_memory.Recall()) == ""
    prompt = graph_module._prompt_with_date(False)
    sent = prompt({"messages": [HumanMessage("hi")], "timezone": None, "profile": "", "memory": prefs + memories})
    text = sent[0].content
    assert text.startswith("You are Wi") and text.index("Where the user lives") < text.index("Reply in Hindi")
    assert text.index("Reply in Hindi") < text.index("Daughter Anya")


def test_remember_and_forget_are_tools_and_forget_waits_for_a_yes():
    assert {"remember", "forget"} <= {t.name for t in BASE_TOOLS}
    assert memory_tool.FORGET_KIND in pending.WRITE_KINDS
    assert memory_tool.FORGET_KIND in drafts_tools.EXECUTE and memory_tool.FORGET_KIND in drafts_tools.CANCELLED


def test_about_me_lists_preferences_and_memories():
    lines = about_me_tool.describe_saved([UserPreference(text="Reply in Hindi")], [UserMemory(text="Anniversary is 3 March")])
    assert lines == ["Their preferences (how they want Wi to treat them):", "  - Reply in Hindi",
                     "What Wi remembers about their life:", "  - Anniversary is 3 March",
                     '(They can say "forget ..." to remove any of it.)']
    assert about_me_tool.describe_saved([], []) == [
        "Their preferences: none saved yet", "What Wi remembers about their life: nothing yet"]


# --- the tables (real Postgres) ---------------------------------------------------

@pytest_asyncio.fixture
async def db():
    async with bound_database(UserPreference, UserMemory, PendingAgentAction) as manager:
        yield manager


async def _memory(db, user_id, **fields):
    async with db.session() as session:
        saved = await user_memory.save(session, user_id, **fields)
        await session.commit()
    return saved


async def _preference(db, user_id, key, text):
    async with db.session() as session:
        replaced = await user_preferences.save(session, user_id, key=key, text_=text)
        await session.commit()
    return replaced


@needs_db
async def test_a_preference_with_the_same_key_is_overwritten(db):
    user_id = await add_user(db)
    assert await _preference(db, user_id, "language", "Reply in Hindi") is None
    assert await _preference(db, user_id, "diet", "Vegetarian") is None
    assert await _preference(db, user_id, "language", "Reply in English") == "Reply in Hindi"
    assert await user_preferences.load(user_id) == ("Reply in English", "Vegetarian")


@needs_db
async def test_only_memories_that_match_the_message_are_recalled(db):
    user_id = await add_user(db)
    await _memory(db, user_id, text_="Daughter Anya goes to school in Koramangala", key="person:anya",
                  triggers=["school", "Anya"])
    await _memory(db, user_id, text_="Wedding anniversary is 3 March", key="anniversary")

    recall = await user_memory.recall(user_id, "which schools have good sports programmes?")
    assert recall.texts == ("Daughter Anya goes to school in Koramangala",) and recall.has_more
    assert (await user_memory.recall(user_id, "hello")).texts == ()
    async with db.session() as session:
        anya = (await session.execute(select(UserMemory).where(UserMemory.key == "person:anya"))).scalar_one()
    assert anya.recall_count == 1 and anya.last_recalled_at is not None


@needs_db
async def test_a_memory_with_the_same_key_replaces_the_old_one_which_stays_as_history(db):
    user_id = await add_user(db)
    first = await _memory(db, user_id, text_="Anya is 6", key="person:anya")
    second = await _memory(db, user_id, text_="Anya is 7", key="person:anya")
    assert second.replaced == ["Anya is 6"]
    async with db.session() as session:
        assert [m.text for m in await user_memory.active(session, user_id)] == ["Anya is 7"]
        old = await session.get(UserMemory, first.memory.id)
    assert old.valid_to is not None and old.superseded_by == second.memory.id


@needs_db
async def test_forget_deletes_the_memory_and_its_history_and_only_this_users(db):
    user_id = await add_user(db)
    someone_else = await add_user(db, phone_number="+14155550999")
    await _memory(db, user_id, text_="Anya is 6", key="person:anya")
    current = await _memory(db, user_id, text_="Anya is 7", key="person:anya")
    await _memory(db, user_id, text_="Anniversary is 3 March", key="anniversary")
    theirs = await _memory(db, someone_else, text_="Anya is 7", key="person:anya")
    async with db.session() as session:
        assert await user_memory.forget(session, user_id, [current.memory.id, theirs.memory.id]) == 1
        await session.commit()
        left = (await session.execute(select(UserMemory.text, UserMemory.user_id))).all()
    assert sorted(left) == sorted([("Anniversary is 3 March", user_id), ("Anya is 7", someone_else)])


@needs_db
async def test_past_the_cap_the_least_useful_memory_retires(db, monkeypatch):
    monkeypatch.setattr(user_memory, "MAX_MEMORIES", 2)
    user_id = await add_user(db)
    await _memory(db, user_id, text_="small detail", key="a", importance=2)
    await _memory(db, user_id, text_="important", key="b", importance=9)
    await _memory(db, user_id, text_="everyday", key="c", importance=5)
    async with db.session() as session:
        assert {m.text for m in await user_memory.active(session, user_id)} == {"important", "everyday"}


@needs_db
async def test_forget_covers_both_and_waits_for_a_yes(db, monkeypatch):
    user_id = await add_user(db)
    await _preference(db, user_id, "diet", "Vegetarian")
    await _memory(db, user_id, text_="Anniversary is 3 March", key="anniversary")
    await _memory(db, user_id, text_="Anya is 7", key="person:anya")

    async def pick(_request, items, *, user_id):
        return [i for i in items if i.text in ("Vegetarian", "Anya is 7")]

    monkeypatch.setattr(memory_tool.memory_shape, "matching", pick)
    config = {"configurable": {"user_id": user_id}}
    reply = await memory_tool.forget.ainvoke({"what": "my diet and Anya"}, config=config)
    assert "- Vegetarian\n- Anya is 7" in reply and "Reply yes" in reply
    assert await user_preferences.load(user_id) == ("Vegetarian",)       # nothing gone before the yes

    reply, _ = await drafts_tools.confirm_pending.coroutine(config=config)
    assert reply == "Done - I've forgotten those 2 things."
    assert await user_preferences.load(user_id) == ()
    async with db.session() as session:
        assert [m.text for m in await user_memory.active(session, user_id)] == ["Anniversary is 3 March"]
        action = (await session.execute(select(PendingAgentAction))).scalar_one()
    assert action.status == PendingActionStatus.EXECUTED


def _remember_call(said):
    return {"name": "remember", "id": "c1", "type": "tool_call",
            "args": {"what": said, "state": {"messages": [HumanMessage(said)]}}}


@needs_db
async def test_remember_puts_each_thing_in_its_place(db, monkeypatch):
    user_id = await add_user(db)
    answers = {
        "always reply in Hindi": shape.Shaped("ok", "preference", "Reply in Hindi", "language"),
        "my daughter Anya is 7": shape.Shaped("ok", "memory", "Daughter Anya is 7", "person:anya", 6, ("Anya",)),
    }

    async def shaped(what, words, saved, *, user_id):
        return answers[words]

    monkeypatch.setattr(memory_tool.memory_shape, "shape", shaped)
    config = {"configurable": {"user_id": user_id}}
    for said in answers:
        result = await memory_tool.remember.ainvoke(_remember_call(said), config=config)
        assert result.content.startswith("I'll remember")
    assert await user_preferences.load(user_id) == ("Reply in Hindi",)
    async with db.session() as session:
        assert [(m.text, m.triggers) for m in await user_memory.active(session, user_id)] == [
            ("Daughter Anya is 7", "Anya")]


@pytest.mark.parametrize("reason", ["not_said_by_user", "sensitive", "location"])
async def test_a_refusal_says_why(monkeypatch, reason):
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
    monkeypatch.setattr(memory_tool.user_preferences, "active", nothing)
    monkeypatch.setattr(memory_tool.user_memory, "active", nothing)
    monkeypatch.setattr(memory_tool.memory_shape, "shape", refused)
    result = await memory_tool.remember.ainvoke(_remember_call("x"), config={"configurable": {"user_id": uuid.uuid4()}})
    assert result.content == memory_tool.REFUSED[reason]


# --- the two model calls (shape.py) --------------------------------------------------

class _Client:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def complete(self, system, prompt, max_tokens, response_format, temperature):
        self.calls.append((system, prompt, response_format["json_schema"]["name"]))
        return self.reply


async def test_shape_sends_the_users_words_and_what_is_saved(monkeypatch):
    client = _Client(_shaped(place="memory", text="Daughter Anya is 7", key="person:anya", triggers=["Anya"]))
    monkeypatch.setattr(shape, "fast_client", lambda usage: client)
    result = await shape.shape("anya is 7", "my daughter Anya is 7", [UserPreference(key="diet", text="Vegetarian")],
                               user_id=uuid.uuid4())
    assert result.ok and result.place == "memory" and result.triggers == ("Anya",)
    [(_system, prompt, name)] = client.calls
    assert "my daughter Anya is 7" in prompt and "[diet] Vegetarian" in prompt and name == "saved_about_user"


async def test_matching_asks_with_the_items_numbered(monkeypatch):
    client = _Client(json.dumps({"numbers": [2]}))
    monkeypatch.setattr(shape, "fast_client", lambda usage: client)
    items = [UserPreference(text="Vegetarian"), UserMemory(text="Anya is 7")]
    assert await shape.matching("forget anya", items, user_id=uuid.uuid4()) == [items[1]]
    assert "1. Vegetarian\n2. Anya is 7" in client.calls[0][1]
    assert await shape.matching("anything", [], user_id=uuid.uuid4()) == []


# --- remember / forget replies (real Postgres) -----------------------------------------

@needs_db
async def test_a_changed_preference_says_what_it_replaced(db, monkeypatch):
    user_id = await add_user(db)
    await _preference(db, user_id, "language", "Reply in English")

    async def shaped(*_a, **_k):
        return shape.Shaped("ok", "preference", "Reply in Hindi", "language")

    monkeypatch.setattr(memory_tool.memory_shape, "shape", shaped)
    result = await memory_tool.remember.ainvoke(_remember_call("reply in hindi from now on"),
                                                config={"configurable": {"user_id": user_id}})
    assert result.content == 'Updated: "Reply in Hindi" (instead of "Reply in English").'


@needs_db
async def test_forget_with_nothing_saved_or_nothing_matching(db, monkeypatch):
    user_id = await add_user(db)
    config = {"configurable": {"user_id": user_id}}
    assert "nothing to forget" in await memory_tool.forget.ainvoke({"what": "everything"}, config=config)
    await _preference(db, user_id, "diet", "Vegetarian")

    async def none(*_a, **_k):
        return []

    monkeypatch.setattr(memory_tool.memory_shape, "matching", none)
    assert (await memory_tool.forget.ainvoke({"what": "my car"}, config=config)).startswith("Nothing I remember matches")


async def test_forget_failure_is_an_ordinary_reply(monkeypatch):
    class Broken:
        async def __aenter__(self):
            raise RuntimeError("db down")

        async def __aexit__(self, *_):
            return False

    monkeypatch.setattr(memory_tool.db_manager, "session", Broken)
    reply = await memory_tool.forget.ainvoke({"what": "x"}, config={"configurable": {"user_id": uuid.uuid4()}})
    assert reply.startswith("I couldn't look that up")
    result = await memory_tool.remember.ainvoke(_remember_call("x"), config={"configurable": {"user_id": uuid.uuid4()}})
    assert result.content == memory_tool.FAILED
