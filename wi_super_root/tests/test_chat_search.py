"""Search over kept chats (agent/memory/chat/search.py, past_chats_tool.py):
what is indexed (never Gmail or Calendar turns), keyword search per user,
and removal with a deleted chat."""
import uuid
from datetime import UTC, datetime, timedelta

import pytest_asyncio
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_common.db.models import ChatSearchEntry
from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.agent.memory.chat import search as chat_search
from wi_super_root.agent.tools.user import past_chats_tool
from wi_super_root.tests._pg import add_user, bound_database, needs_db

OCT = datetime(2026, 10, 12, 9, 0, tzinfo=UTC)


def _turns():
    call = {"name": "search_emails", "args": {"query": "bank"}, "id": "c1"}
    at = thread_messages.stamped_id
    return [HumanMessage("Suggest a quiet hotel in Goa", id=at(OCT)),
            AIMessage("Try Ahilya by the Sea in Nerul.", id=at(OCT)),
            HumanMessage("find my bank email", id=at(OCT + timedelta(days=1))),
            AIMessage("", tool_calls=[call], id=at(OCT + timedelta(days=1))),
            ToolMessage("Your OTP is 448812", name="search_emails", tool_call_id="c1", id=at(OCT + timedelta(days=1))),
            AIMessage("Your bank wrote: OTP 448812", id=at(OCT + timedelta(days=1)))]


def _times(messages):
    return {m.id: thread_messages.stamped_time(m) for m in messages}


def test_the_users_words_and_wis_replies_are_indexed_never_a_gmail_turns_reply():
    rows = chat_search.entries(_turns(), _times(_turns()))
    assert [(role, said) for _, role, _, said in rows] == [
        ("user", "Suggest a quiet hotel in Goa"), ("wi", "Try Ahilya by the Sea in Nerul."),
        ("user", "find my bank email")]
    assert not any("448812" in said for *_, said in rows)


def test_the_tool_result_is_dated_and_marked_as_earlier_conversations():
    text = past_chats_tool.found_text([chat_search.Found(OCT, "wi", "Try Ahilya by the Sea in Nerul.")])
    assert "[Mon 12 Oct 2026] Wi: Try Ahilya by the Sea in Nerul." in text
    assert "earlier conversations" in text.splitlines()[0]


@pytest_asyncio.fixture
async def db():
    async with bound_database(ChatSearchEntry) as manager:
        yield manager


@needs_db
async def test_index_then_find_by_any_word_only_for_that_user_and_forget_with_the_chat(db):
    user_id, other = await add_user(db), await add_user(db, phone_number="+14155550124")
    turns = _turns()
    assert await chat_search.index(user_id, str(user_id), turns, _times(turns)) == 3
    assert await chat_search.index(user_id, str(user_id), turns, _times(turns)) == 3     # again: no duplicates
    found = await chat_search.find(user_id, "which hotel in goa?")       # the reply comes with the question
    assert [f.text for f in found] == ["Suggest a quiet hotel in Goa", "Try Ahilya by the Sea in Nerul."]
    found = await chat_search.find(user_id, "Ahilya")                    # and the question with the reply
    assert [f.text for f in found] == ["Suggest a quiet hotel in Goa", "Try Ahilya by the Sea in Nerul."]
    assert await chat_search.find(other, "hotel goa") == []
    assert await chat_search.find(user_id, "OTP") == []
    await chat_search.forget_thread(str(user_id))
    assert await chat_search.find(user_id, "hotel") == []


@needs_db
async def test_the_tool_says_so_when_nothing_matches(db):
    user_id = await add_user(db)
    result = await past_chats_tool.search_past_chats.ainvoke(
        {"query": "hotel"}, config={"configurable": {"user_id": user_id}})
    assert result == past_chats_tool.NOTHING
    assert uuid.UUID(str(user_id))
