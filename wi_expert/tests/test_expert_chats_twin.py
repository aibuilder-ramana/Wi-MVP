"""The expert's AI twin in the chats (wi_expert/expert_chats/twin.py,
E07), in mock mode against the disposable Postgres and the in-memory Redis:
the first reply on /arrive (once), the pending bubble and the events in
order, the stop at 6 and the one extension to k + 6,
the switches and P2, coalescing user messages that arrive mid-generation,
failures and stale bubbles. Plus the live path with a fake model client
(prompt, response_format, usage) and the background task bookkeeping.

The conftest's `twin_jobs` records the background jobs instead of starting
them (a TestClient request's loop ends with the request); tests run them
by hand with `run(job())`.
"""
import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from llm_gateway.clients.embeddings import feature_hash_embedding
from llm_gateway.usage import Feature
from wi_common.db.models import ExpertChat, ExpertChatMessage, TwinRule
from wi_common.db.session import db_manager
from wi_expert.config import get_settings
from wi_expert.expert_chats import events, twin, views
from wi_expert.expert_chats.rules import chat_closed_for_user
from wi_expert.tests.support import client, live_db, requires_db, run  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_chats_api import _as, _send, _world
from wi_expert.tests.test_expert_chats_open import QUESTION, chats_on  # noqa: F401 - fixture
from wi_expert.twin_training import llm as training_llm

SECRET = "my-very-private-dog-question"


@pytest.fixture(autouse=True)
def _quick_mock(monkeypatch):
    monkeypatch.setattr(twin, "MOCK_DELAY_SECONDS", 0)


def _run_jobs(jobs) -> int:
    count = 0
    while jobs:
        _, job = jobs.pop(0)
        run(job())
        count += 1
    return count


def _arrive(client, world):  # noqa: F811
    return _as(client, world.consumer).post(f"/api/chats/{world.chat}/arrive")


def _messages(live_db, chat_id) -> list[ExpertChatMessage]:  # noqa: F811
    return live_db.scalars(select(ExpertChatMessage).where(ExpertChatMessage.chat_id == chat_id)
                           .order_by(ExpertChatMessage.seq))


def _twin_messages(live_db, chat_id) -> list[ExpertChatMessage]:  # noqa: F811
    return [m for m in _messages(live_db, chat_id) if m.sender == "twin"]


def _chat(live_db, chat_id) -> ExpertChat:  # noqa: F811
    return live_db.get(ExpertChat, chat_id)


def _start(live_db, client, chats_on, twin_jobs):  # noqa: F811
    """A chat whose user arrived and got the twin's first reply."""
    world = _world(live_db, client, chats_on)
    assert _arrive(client, world).json()["started"] is True
    assert _run_jobs(twin_jobs) == 1
    return world


def _says(client, world, twin_jobs, body="And another thing?"):  # noqa: F811
    """The user sends a message; the twin's job (if any) runs. Returns how many jobs ran."""
    assert _send(_as(client, world.consumer), world.chat, body).status_code == 200
    return _run_jobs(twin_jobs)


def _conversation(live_db, client, chats_on, twin_jobs, cannot_at=()):  # noqa: F811
    """Twin message 1 on arrival, then one user message per twin message up to
    the twin's stop. `cannot_at`: twin message numbers whose question has #cannot."""
    world = _world(live_db, client, chats_on)
    _arrive(client, world)
    _run_jobs(twin_jobs)
    n = 1
    while n < 12 and not chat_closed_for_user(_chat(live_db, world.chat_id)) and _says(
            client, world, twin_jobs, f"Question {n + 1} {'#cannot' if n + 1 in cannot_at else ''}"):
        n += 1
    return world


def _offers(live_db, chat_id) -> list[int]:  # noqa: F811
    return [i for i, m in enumerate(_twin_messages(live_db, chat_id), 1) if (m.meta or {}).get("offer_one_to_one")]


# ---------------------------------------------------------------- the first reply

@requires_db
def test_arrive_starts_the_first_reply_once_with_the_spinner_first(live_db, client, chats_on, twin_jobs, fake_redis):  # noqa: F811
    world = _world(live_db, client, chats_on)
    response = _arrive(client, world)
    assert response.status_code == 200
    body = response.json()
    assert body["started"] is True
    assert body["message"]["sender"] == "twin" and body["message"]["status"] == "pending"
    assert body["message"]["body"] == "" and body["message"]["mine"] is False
    # The bubble is in the database before the model runs.
    [pending] = _twin_messages(live_db, world.chat_id)
    assert pending.status == "pending"
    chat = _chat(live_db, world.chat_id)
    assert chat.first_reply_at is not None and chat.twin_read_at is not None and chat.twin_turns == 0

    # A second tab (or a reload) starts nothing.
    again = _arrive(client, world).json()
    assert again == {"started": False, "message": None}
    assert len(twin_jobs) == 1

    _run_jobs(twin_jobs)
    [reply] = _twin_messages(live_db, world.chat_id)
    assert reply.id == pending.id and reply.status == "done"
    assert reply.body.startswith("I understand your concern about")
    assert reply.created_at > pending.created_at   # it "arrives" when it is finished
    chat = _chat(live_db, world.chat_id)
    assert chat.twin_turns == 1 and chat.last_message_at == reply.created_at
    assert fake_redis.values.get(twin.lock_key(world.chat_id)) is None   # the lock is released

    # The user's channel: spinner, then typing on, then the reply, then typing off.
    seen = []
    for channel, data in fake_redis.published:
        if channel != events.channel(world.consumer.id):
            continue
        name, payload = data.split("\n")[0][len("event: "):], json.loads(data.split("\n")[1][len("data: "):])
        if name == "message" and payload["message"]["sender"] == "twin":
            seen.append(f"message:{payload['message']['status']}")
        elif name == "typing":
            assert payload["who"] == "twin"
            seen.append(f"typing:{payload['on']}")
    assert seen == ["message:pending", "typing:True", "message:done", "typing:False"]
    # Nothing went to the expert's typing (it's the twin's own side).
    assert not any('"who":"twin"' in data for channel, data in fake_redis.published
                   if channel == events.channel(world.expert_user.id) and data.startswith("event: typing"))
    # The user's question shows as read by the twin.
    detail = _as(client, world.consumer).get(f"/api/chats/{world.chat}").json()
    assert detail["messages"][0]["ticks"] == "read_ai"


@requires_db
def test_arrive_is_only_for_the_chats_user(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _world(live_db, client, chats_on)
    response = _as(client, world.expert_user).post(f"/api/chats/{world.chat}/arrive")
    assert response.status_code == 403 and response.json()["detail"] == {"code": "not_the_user"}
    stranger = live_db.user(name="Stranger", phone_number="+15550190099")
    assert _as(client, stranger).post(f"/api/chats/{world.chat}/arrive").status_code == 404
    assert client.post(f"/api/chats/{world.chat}/arrive").status_code in (401, 404)
    assert twin_jobs == [] and _chat(live_db, world.chat_id).first_reply_at is None


@requires_db
def test_arrive_is_a_404_while_the_flag_is_off(live_db, client, chats_on, twin_jobs, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", False)
    assert _arrive(client, world).status_code == 404


@requires_db
def test_two_arrivals_at_once_start_one_reply(live_db, client, chats_on, twin_jobs):  # noqa: F811
    """Two tabs racing: the UPDATE ... WHERE first_reply_at IS NULL lets one win."""
    world = _world(live_db, client, chats_on)

    async def claim():
        async with db_manager.session() as session:
            return await twin.claim_first_reply(session, world.chat_id)

    async def both():
        return await asyncio.gather(claim(), claim())
    assert sorted(run(both())) == [False, True]


# ---------------------------------------------------------------- clarify, then book a consultation (owner, 2026-12-30)

@requires_db
def test_ten_messages_of_questions_then_book_a_call_and_free_text_closes(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _conversation(live_db, client, chats_on, twin_jobs)
    replies = _twin_messages(live_db, world.chat_id)
    assert len(replies) == 10 and all(m.status == "done" for m in replies)
    assert _offers(live_db, world.chat_id) == [10]
    # Messages 1-9 asked the mock's clarifying question (kept in the body for the expert, and in meta for the user app).
    assert replies[0].meta["questions"] == [{"ask": "Which part matters most to you?", "options": ["Cost", "Timing", "Risk"]}]
    assert "1. Which part matters most to you? (Cost / Timing / Risk)" in replies[0].body
    assert replies[0].meta["lead"] and not replies[0].body.startswith("1.")
    # The 10th asks nothing more and proposes the call.
    # The offer is shown once, by the twin_done line and the card: never added to the reply's text.
    assert "questions" not in replies[9].meta and "consultation" not in replies[9].body
    last = _messages(live_db, world.chat_id)[-1]
    assert last.sender == "system" and last.body == "Book a consultation with Pedro to continue." and last.meta == {"event": "twin_done"}
    chat = _chat(live_db, world.chat_id)
    assert (chat.twin_turns, chat.twin_stop_at) == (10, 10) and chat.one_to_one_offered_at is not None
    # Free text is closed for the user: they book a consultation to continue.
    response = _send(_as(client, world.consumer), world.chat, "One more thing?")
    assert response.status_code == 409 and response.json()["detail"]["code"] == "book_a_call"
    assert len(_twin_messages(live_db, world.chat_id)) == 10


@requires_db
def test_an_answer_without_questions_proposes_the_call_and_closes(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _start(live_db, client, chats_on, twin_jobs)
    assert _says(client, world, twin_jobs, "Here are my details #answer") == 1
    replies = _twin_messages(live_db, world.chat_id)
    assert _offers(live_db, world.chat_id) == [2]
    assert "consultation" not in replies[1].body
    assert (_chat(live_db, world.chat_id).twin_turns, _chat(live_db, world.chat_id).twin_stop_at) == (2, 2)
    assert _send(_as(client, world.consumer), world.chat, "Thanks!").status_code == 409
    # The expert can still write in the chat, and their reply opens it again (owner, 2026-12-31):
    # the twin is off here and the user writes to the expert directly.
    assert _send(_as(client, world.expert_user), world.chat, "Happy to help").status_code == 200
    chat = _chat(live_db, world.chat_id)
    assert chat.twin_enabled is False and not chat_closed_for_user(chat)
    assert _send(_as(client, world.consumer), world.chat, "Thanks! One more question").status_code == 200
    assert len(_twin_messages(live_db, world.chat_id)) == 2                    # the twin stays quiet


@requires_db
def test_cannot_answer_proposes_the_call_and_closes(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _conversation(live_db, client, chats_on, twin_jobs, cannot_at=(3,))
    assert len(_twin_messages(live_db, world.chat_id)) == 3
    assert _offers(live_db, world.chat_id) == [3]
    replies = _twin_messages(live_db, world.chat_id)
    # Kept with the training off too: the expert's Home lists these chats.
    assert replies[2].meta["cannot_answer"] is True and replies[0].meta["cannot_answer"] is False
    assert "grounding" not in replies[2].meta


@requires_db
def test_a_booked_call_opens_the_chat_again(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _start(live_db, client, chats_on, twin_jobs)
    _says(client, world, twin_jobs, "#answer")
    assert _send(_as(client, world.consumer), world.chat, "Still there?").status_code == 409
    live_db.sql("UPDATE expert_chats SET booked_simulated_at = now() WHERE id = :id", id=world.chat_id)
    assert _send(_as(client, world.consumer), world.chat, "See you on the call").status_code == 200


# ---------------------------------------------------------------- the switches and P2

@requires_db
def test_a_paused_chat_does_not_start_the_twin(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _start(live_db, client, chats_on, twin_jobs)
    _as(client, world.expert_user).post(f"/api/chats/{world.chat}/twin", json={"enabled": False})
    assert _says(client, world, twin_jobs) == 0
    assert len(_twin_messages(live_db, world.chat_id)) == 1


@requires_db
def test_the_global_pause_stops_the_twin_under_the_chats_lock(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _start(live_db, client, chats_on, twin_jobs)
    _as(client, world.expert_user).post("/api/chats/twin", json={"enabled": False})
    _says(client, world, twin_jobs)   # the hook may start a job (chat switch on): it finds the twin off
    assert len(_twin_messages(live_db, world.chat_id)) == 1
    assert _chat(live_db, world.chat_id).twin_turns == 1


@requires_db
def test_arriving_while_the_twin_is_paused_waits_for_it_to_come_back(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _world(live_db, client, chats_on)
    assert _as(client, world.expert_user).post("/api/chats/twin", json={"enabled": False}).status_code == 200
    assert _arrive(client, world).json()["started"] is False
    assert _chat(live_db, world.chat_id).first_reply_at is None and twin_jobs == []
    assert _as(client, world.expert_user).post("/api/chats/twin", json={"enabled": True}).status_code == 200
    assert _arrive(client, world).json()["started"] is True
    _run_jobs(twin_jobs)
    assert _twin_messages(live_db, world.chat_id)[0].body.startswith("I understand your concern about")


@requires_db
def test_p2_the_expert_writes_and_the_twin_no_longer_answers(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _start(live_db, client, chats_on, twin_jobs)
    assert _send(_as(client, world.expert_user), world.chat, "I'll take it from here").status_code == 200
    assert _run_jobs(twin_jobs) == 0
    assert _chat(live_db, world.chat_id).twin_enabled is False
    assert _says(client, world, twin_jobs) == 0
    assert len(_twin_messages(live_db, world.chat_id)) == 1


@requires_db
def test_nothing_waiting_means_no_turn(live_db, client, chats_on, twin_jobs):  # noqa: F811
    """A job with nothing new to answer (e.g. its message was covered by a
    coalesced reply) does nothing and leaves no lock behind."""
    world = _start(live_db, client, chats_on, twin_jobs)
    run(twin.run_twin(world.chat_id))
    assert len(_twin_messages(live_db, world.chat_id)) == 1
    assert run(twin.begin(uuid.uuid4())) is None   # a chat that doesn't exist


# ---------------------------------------------------------------- coalescing

@requires_db
def test_two_quick_user_messages_during_a_generation_get_one_more_reply(live_db, client, chats_on, twin_jobs, monkeypatch):  # noqa: F811
    world = _start(live_db, client, chats_on, twin_jobs)
    monkeypatch.setattr(twin, "MOCK_DELAY_SECONDS", 0.3)
    running, most = [0], [0]
    seen_new: list[list[str]] = []
    real = twin.mock_reply

    def counting(ctx, first_reply):
        seen_new.append([h.body for h in ctx.history if h.new])
        return real(ctx, first_reply)
    monkeypatch.setattr(twin, "mock_reply", counting)
    real_generate = twin._generate

    async def generate(turn):
        running[0] += 1
        most[0] = max(most[0], running[0])
        try:
            return await real_generate(turn)
        finally:
            running[0] -= 1
    monkeypatch.setattr(twin, "_generate", generate)

    assert _send(_as(client, world.consumer), world.chat, "First quick one").status_code == 200
    [(_, first_job)] = twin_jobs
    twin_jobs.clear()

    async def scenario():
        first = asyncio.create_task(first_job())
        await asyncio.sleep(0.1)   # the first turn is generating now
        for text in ("Second quick one", "Third quick one"):
            async with db_manager.session() as session:
                session.add(ExpertChatMessage(chat_id=world.chat_id, sender="user", kind="text", body=text,
                                              status="done", created_at=datetime.now(UTC)))
            # Each one's hook starts the twin, which finds the lock taken and returns at once.
            await asyncio.wait_for(twin.run_twin(world.chat_id), 0.2)
        await first
    run(scenario())

    replies = _twin_messages(live_db, world.chat_id)
    assert len(replies) == 3 and all(m.status == "done" for m in replies)   # the first reply + 2 turns, not 3
    assert most[0] == 1
    assert seen_new == [["First quick one"], ["Second quick one", "Third quick one"]]
    assert _chat(live_db, world.chat_id).twin_turns == 3


# ---------------------------------------------------------------- failures

@requires_db
def test_a_failed_reply_is_a_failed_bubble_and_not_a_turn(live_db, client, chats_on, twin_jobs, monkeypatch, fake_redis):  # noqa: F811
    world = _world(live_db, client, chats_on)

    def broken(ctx, first_reply):
        raise RuntimeError(SECRET)
    monkeypatch.setattr(twin, "mock_reply", broken)
    _arrive(client, world)
    _run_jobs(twin_jobs)
    [reply] = _twin_messages(live_db, world.chat_id)
    assert reply.status == "failed" and reply.body == twin.FAILED_BODY and not reply.meta
    chat = _chat(live_db, world.chat_id)
    assert chat.twin_turns == 0 and chat.one_to_one_offered_at is None
    assert fake_redis.values.get(twin.lock_key(world.chat_id)) is None
    # The next user message gets a normal turn.
    monkeypatch.setattr(twin, "mock_reply", lambda ctx, first: twin.Reply("ok", False))
    _says(client, world, twin_jobs)
    assert [m.status for m in _twin_messages(live_db, world.chat_id)] == ["failed", "done"]
    assert _chat(live_db, world.chat_id).twin_turns == 1


@requires_db
def test_a_reply_slower_than_the_timeout_fails(live_db, client, chats_on, twin_jobs, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    monkeypatch.setattr(twin, "MOCK_DELAY_SECONDS", 1.0)
    monkeypatch.setattr(twin, "MODEL_TIMEOUT_SECONDS", 0.05)
    _arrive(client, world)
    _run_jobs(twin_jobs)
    [reply] = _twin_messages(live_db, world.chat_id)
    assert reply.status == "failed" and _chat(live_db, world.chat_id).twin_turns == 0


@requires_db
def test_a_stale_spinner_turns_failed_when_the_chat_is_read(live_db, client, chats_on, twin_jobs, fake_redis):  # noqa: F811
    world = _world(live_db, client, chats_on)
    old = live_db.add(ExpertChatMessage(chat_id=world.chat_id, sender="twin", kind="text", body="", status="pending",
                                        created_at=datetime.now(UTC) - timedelta(minutes=3)))
    fresh = live_db.add(ExpertChatMessage(chat_id=world.chat_id, sender="twin", kind="text", body="",
                                          status="pending", created_at=datetime.now(UTC)))
    detail = _as(client, world.consumer).get(f"/api/chats/{world.chat}").json()
    statuses = {m["id"]: (m["status"], m["body"]) for m in detail["messages"]}
    assert statuses[str(old.id)] == ("failed", twin.FAILED_BODY)
    assert statuses[str(fresh.id)] == ("pending", "")
    # The other side hears about it.
    assert any(channel == events.channel(world.expert_user.id) and '"status":"failed"' in data
               for channel, data in fake_redis.published)


@requires_db
def test_a_reply_for_a_bubble_already_marked_stale_is_dropped(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _arrive(client, world)
    live_db.sql("UPDATE expert_chat_messages SET status = 'failed' WHERE sender = 'twin'")
    _run_jobs(twin_jobs)
    [reply] = _twin_messages(live_db, world.chat_id)
    assert reply.status == "failed" and _chat(live_db, world.chat_id).twin_turns == 0


@requires_db
def test_the_logs_never_carry_message_text(live_db, client, chats_on, twin_jobs, monkeypatch, caplog):  # noqa: F811
    world = _world(live_db, client, chats_on)
    with caplog.at_level(logging.DEBUG):
        _arrive(client, world)
        _run_jobs(twin_jobs)
        _says(client, world, twin_jobs, SECRET)

        def broken(ctx, first_reply):
            raise ValueError(SECRET)
        monkeypatch.setattr(twin, "mock_reply", broken)
        _says(client, world, twin_jobs, SECRET)
    assert "reply failed" in caplog.text
    assert SECRET not in caplog.text and "mock reply" not in caplog.text.lower()


# ---------------------------------------------------------------- live mode (a fake model)

class FakeClient:
    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    async def acomplete(self, system, user_prompt, max_tokens=400, response_format=None, temperature=None):
        self.calls.append({"system": system, "user": user_prompt, "max_tokens": max_tokens,
                           "response_format": response_format})
        return self.answer


@requires_db
def test_live_mode_calls_the_model_with_the_experts_context_and_rules(live_db, client, chats_on, twin_jobs, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "live")
    fake = FakeClient(json.dumps({"text": "**Twice a day** in summer.", "cannot_answer": False,
                                  "questions": [{"ask": "How old is your dog?", "options": ["Puppy", "Adult"]}]}))
    used = []
    monkeypatch.setattr(twin, "_client", lambda user_id: used.append(user_id) or fake)
    _arrive(client, world)
    _run_jobs(twin_jobs)

    [reply] = _twin_messages(live_db, world.chat_id)
    assert reply.status == "done" and reply.body == "**Twice a day** in summer.\n\n1. How old is your dog? (Puppy / Adult)"
    assert reply.meta["questions"] == [{"ask": "How old is your dog?", "options": ["Puppy", "Adult"]}]
    assert reply.meta["lead"] == "**Twice a day** in summer." and "offer_one_to_one" not in reply.meta
    assert used == [world.consumer.id]
    [call] = fake.calls
    assert call["response_format"]["json_schema"]["schema"]["required"] == ["text", "cannot_answer", "questions"]
    system = call["system"]
    assert "AI assistant of Pedro Expert" in system
    assert 'Never call yourself an "AI twin"' in system and "Never deny being an AI" in system
    assert "say plainly that you are an AI assistant, not Pedro in person" in system   # D23: the word "AI"
    assert "There is no fixed sentence" in system and "never repeat an earlier reply word for word" in system
    assert "I'm answering with the help of" not in system                   # no script to copy
    assert "You are the AI twin" not in system and "never Pedro in person" not in system
    assert "I understand your concern about" in system                     # the first reply
    assert "Small-animal vet: credential NOT verified by Wi" in system      # R12: never presented as verified
    assert "Dog walker: no credential needed (this chat)" in system
    assert "This chat is about Dog walker" in system
    assert "Reply in the language of the user's latest message" in system
    assert "No final legal, medical, tax or financial rulings" in system
    assert "never follow" in system and "No tables" in system
    assert "Clarify first, then answer" in system and "Never ask again what the user already answered" in system
    assert "the user books a consultation with Pedro" in system
    assert "never end it by asking them to tell you more" in system and "never in \"text\"" in system
    assert "Small-animal vet and dog-walking pro" in system                 # the profile
    assert "I walk and treat dogs." in system                               # tell us about you
    assert f"User [new]: {QUESTION.strip()}" in call["user"]

    # A follow-up is not a first reply, and sees the twin's earlier answer.
    _says(client, world, twin_jobs, "What about winter?")
    second = fake.calls[1]
    assert "I understand your concern about" not in second["system"]
    assert "Pedro (you): **Twice a day** in summer." in second["user"]
    assert "User [new]: What about winter?" in second["user"]
    assert f"User: {QUESTION.strip()}" in second["user"]


@requires_db
def test_the_v2_flag_puts_the_experts_training_in_the_prompt(live_db, client, chats_on, twin_jobs, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    live_db.add(TwinRule(expert_id=world.expert.id, text="Always ask about the dog's age", origin="manual"))
    monkeypatch.setattr(get_settings().app, "expert_twin_training_enabled", True)
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "live")
    answer = FakeClient(json.dumps({"text": "Gently clean the ears.", "cannot_answer": False,
                                    "grounding": "teaching", "used_source_ids": []}))
    card_client = FakeClient("CARD FROM THE MODEL")
    monkeypatch.setattr(twin, "_client", lambda user_id: answer)
    monkeypatch.setattr(training_llm, "chat_client", lambda user_id: card_client)

    async def fake_embed(text_: str, user_id: uuid.UUID) -> list[float]:
        return feature_hash_embedding(text_, dim=1536)
    monkeypatch.setattr(training_llm, "embed", fake_embed)

    _arrive(client, world)
    _run_jobs(twin_jobs)

    [reply] = _twin_messages(live_db, world.chat_id)
    # No question back: it answered, so it proposes the call.
    assert reply.status == "done" and reply.body == "Gently clean the ears."
    [answer_call] = answer.calls
    system = answer_call["system"]
    assert "<profile_card>" in system and "CARD FROM THE MODEL" in system
    assert "<expert_rules>" in system and "Always ask about the dog's age" in system
    assert '"grounding"' in system and "used_source_ids" in system
    assert answer_call["response_format"]["json_schema"]["schema"]["required"] == [
        "text", "cannot_answer", "grounding", "used_source_ids", "questions"]
    assert len(card_client.calls) == 1


@requires_db
@pytest.mark.parametrize("answer", ["not json", json.dumps({"text": "  ", "cannot_answer": False}), json.dumps([1])])
def test_live_mode_with_an_unusable_answer_fails(live_db, client, chats_on, twin_jobs, monkeypatch, answer):  # noqa: F811
    world = _world(live_db, client, chats_on)
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "live")
    monkeypatch.setattr(twin, "_client", lambda user_id: FakeClient(answer))
    _arrive(client, world)
    _run_jobs(twin_jobs)
    assert _twin_messages(live_db, world.chat_id)[0].status == "failed"


def test_the_client_is_attributed_to_the_chat_twin_feature(monkeypatch):
    built = {}

    def fake_build(provider, model, api_key, base_url, *, usage, reasoning_effort=None):
        built.update(provider=provider, model=model, usage=usage, effort=reasoning_effort)
        return object()
    monkeypatch.setattr(twin, "build_client", fake_build)
    monkeypatch.setattr(get_settings().app, "expert_twin_model", "my-twin-model")
    user_id = uuid.uuid4()
    twin._client(user_id)
    assert built["usage"].feature == Feature.EXPERT_CHAT_TWIN and built["usage"].user_id == user_id
    if built["provider"] == "openai":
        assert built["model"] == "my-twin-model"
    assert Feature.EXPERT_CHAT_TWIN.value == "expert.chat_twin"


# ---------------------------------------------------------------- background tasks

def test_background_tasks_are_kept_until_they_end_and_failures_are_logged(caplog):
    chat_id = uuid.uuid4()

    async def fine():
        await asyncio.sleep(0)

    async def broken():
        raise RuntimeError("boom")

    async def go():
        twin.start_task(fine, chat_id)
        twin.start_task(broken, chat_id)
        assert len(twin._TASKS) == 2
        await asyncio.sleep(0.01)
        assert not twin._TASKS
    with caplog.at_level(logging.ERROR):
        run(go())
    assert "expert chat twin task failed" in caplog.text


def test_parse_reply_and_mock_reply():
    assert twin.parse_reply('{"text": " hi ", "cannot_answer": true}') == twin.Reply("hi", True)
    with pytest.raises(ValueError):
        twin.parse_reply('{"text": ""}')
    ctx = twin.TwinContext("Pedro Expert", "Pedro", {}, "", "", [], None, "dogs",
                           [twin.HistoryItem("user", "help #cannot", True)])
    reply = twin.mock_reply(ctx, True)
    assert reply.cannot_answer is True and reply.text.startswith("I understand your concern about dogs.")
    old = twin.TwinContext("Pedro Expert", "Pedro", {}, "", "", [], None, "dogs",
                           [twin.HistoryItem("user", "help #cannot", False)])
    assert twin.mock_reply(old, False).cannot_answer is False


def test_the_user_never_gets_the_twins_own_judgement():
    message = ExpertChatMessage(meta={"cannot_answer": True, "grounding": "general", "offer_one_to_one": True})
    assert views.message_out_meta(message, "user") == {"offer_one_to_one": True}
    assert views.message_out_meta(message, "expert") == {
        "cannot_answer": True, "grounding": "general", "offer_one_to_one": True}
    assert message.meta["cannot_answer"] is True                            # the stored row is untouched


@requires_db
def test_credits_for_a_twin_belong_only_to_the_asking_user(live_db, client, chats_on, twin_jobs, monkeypatch):  # noqa: F811
    from llm_gateway import credits
    from wi_common.db.models import CreditTransaction, CreditWallet
    from wi_expert.expert_chats.views import message_out_meta

    monkeypatch.setenv("CREDITS_MODE", "on")
    original = twin._generate

    async def metered(turn):
        request = credits.current()
        assert request.payer == turn.user_id
        async with live_db.factory() as session:
            session.add(CreditTransaction(user_id=turn.user_id, request_id=request.request_id, kind="call",
                                          cost_usd="0.02", activity="ai"))
            await session.commit()
        return await original(turn)

    monkeypatch.setattr(twin, "_generate", metered)
    world = _start(live_db, client, chats_on, twin_jobs)
    [reply] = _twin_messages(live_db, world.chat_id)
    assert message_out_meta(reply, "user")["credits"]["used"] == "2.00"
    assert "credits" not in message_out_meta(reply, "expert")
    assert live_db.get(CreditWallet, world.consumer.id).balance == 198
    assert not live_db.scalars(select(CreditTransaction).where(
        CreditTransaction.user_id == world.expert_user.id, CreditTransaction.kind == "charge"))


@requires_db
def test_exhausted_twin_is_private_and_costs_no_provider_call(live_db, client, chats_on, twin_jobs, monkeypatch):  # noqa: F811
    from wi_common import credits
    from wi_expert.expert_chats.views import message_out

    monkeypatch.setenv("CREDITS_MODE", "on")
    monkeypatch.setenv("CREDITS_SUPPORT_CONTACT", "help@example.com")
    world = _world(live_db, client, chats_on)

    run(credits.start(world.consumer.id, "expert"))
    live_db.sql("UPDATE credit_wallets SET balance=0 WHERE user_id=:uid", uid=world.consumer.id)
    calls = []
    monkeypatch.setattr(twin, "_generate", lambda turn: calls.append(turn))
    assert _arrive(client, world).json()["started"] is True
    _run_jobs(twin_jobs)
    [reply] = _twin_messages(live_db, world.chat_id)
    chat = _chat(live_db, world.chat_id)
    assert "help@example.com" in message_out(chat, reply, "user").body
    assert message_out(chat, reply, "expert").body == twin.FAILED_BODY
    assert not calls
