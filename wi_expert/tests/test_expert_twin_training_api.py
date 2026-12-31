"""The training API (X04): questions/answers, pick/correct, challenge/verdict,
rules, knowledge and delete-all. Real Postgres, mock model, no OpenAI call.
"""
import asyncio
import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from llm_gateway.usage import Feature
from wi_common.db.models import (
    Expert,
    ExpertChatMessage,
    LLMUsageDaily,
    TwinExample,
    TwinLearned,
    TwinProfileCard,
    TwinQuestionSet,
    TwinRule,
    TwinSource,
    TwinTestRun,
    User,
)
from wi_expert.config import get_settings
from wi_expert.tests.support import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_chats_api import _world
from wi_expert.tests.test_expert_chats_open import _seed, chats_on  # noqa: F401 - fixtures/helpers
from wi_expert.twin_training import questions

pytestmark = pytest.mark.skipif(not os.environ.get("NUDGES_TEST_DATABASE_URL"),
                                reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")


@pytest.fixture
def training_on(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_training_enabled", True)
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "mock")


def _expert(live_db) -> Expert:
    expert_id = _seed(live_db)
    return live_db.get(Expert, expert_id)


def _sign(client, user: User):
    client.cookies.clear()
    return sign_in(client, user.id)


def _questions(client) -> list[dict]:
    response = client.get("/api/me/expert/twin/train/questions")
    assert response.status_code == 200
    return response.json()["questions"]


@requires_db
def test_the_training_flag_off_is_a_404(live_db, client):
    expert = _expert(live_db)
    response = _sign(client, live_db.get(User, expert.user_id)).get("/api/me/expert/twin/train/questions")
    assert response.status_code == 404


@requires_db
def test_a_signed_in_user_without_an_expert_gets_404(live_db, client, training_on):
    user = live_db.user(name="No Expert", phone_number="+15550190001")
    response = _sign(client, user).get("/api/me/expert/twin/train/questions")
    assert response.status_code == 404 and response.json()["detail"]["code"] == "no_expert"


@requires_db
def test_questions_and_answers_are_stable_and_never_repeat_a_teaching(live_db, client, training_on, monkeypatch):
    monkeypatch.setattr(questions, "TEMPLATES", (
        "Known question?", "Second question?", "Third question?", "Fourth question?", "Fifth question?",
    ))
    expert = _expert(live_db)
    live_db.add(TwinExample(expert_id=expert.id, kind="picked", question="Known question?",
                            answer="a", origin="train_pick"))
    me = _sign(client, live_db.get(User, expert.user_id))
    first = _questions(me)
    assert len(first) == 4
    assert [q["id"] for q in _questions(me)] == [q["id"] for q in first]
    assert "Known question?" not in [q["text"] for q in first]

    one = first[0]
    answers = me.post("/api/me/expert/twin/train/answers", json={"question_id": one["id"]})
    assert answers.status_code == 200
    body = answers.json()["answers"]
    assert 2 <= len(body) <= 3 and all(a["grounding"] == "general" for a in body)
    again = me.post("/api/me/expert/twin/train/answers", json={"question_id": one["id"]}).json()["answers"]
    assert again == body


@requires_db
def test_a_real_question_is_rewritten_without_pii_in_mock(live_db):
    expert = _expert(live_db)
    raw = "My name is Alice and my dog is called Buster"
    generic = asyncio.run(questions._rewrite(raw, "pet care", expert.user_id))
    assert generic == "A common question about pet care" and "Alice" not in generic and "Buster" not in generic


@requires_db
def test_pick_all_correct_saves_one_example_and_rotates_the_set(live_db, client, training_on):
    expert = _expert(live_db)
    me = _sign(client, live_db.get(User, expert.user_id))
    [question] = _questions(me)[:1]
    answers = me.post("/api/me/expert/twin/train/answers", json={"question_id": question["id"]}).json()["answers"]
    ids = [a["id"] for a in answers]
    response = me.post("/api/me/expert/twin/train/pick", json={
        "question_id": question["id"], "correct": ids, "best": ids[0],
    })
    assert response.status_code == 200 and response.json()["needs_correction"] is False
    example_id = response.json()["example_id"]
    assert example_id
    # Idempotent after the set is gone.
    again = me.post("/api/me/expert/twin/train/pick", json={
        "question_id": question["id"], "correct": ids, "best": ids[0],
    })
    assert again.json()["example_id"] == example_id
    assert question["id"] not in [q["id"] for q in _questions(me)]
    examples = me.get("/api/me/expert/twin/knowledge").json()["examples"]
    assert any(e["id"] == example_id and e["kind"] == "picked" for e in examples)


@requires_db
def test_pick_partial_needs_correction_and_correct_saves_even_if_embedding_fails(
        live_db, client, training_on, monkeypatch):
    expert = _expert(live_db)
    me = _sign(client, live_db.get(User, expert.user_id))
    [question] = _questions(me)[:1]
    answers = me.post("/api/me/expert/twin/train/answers", json={"question_id": question["id"]}).json()["answers"]
    first = answers[0]["id"]
    partial = me.post("/api/me/expert/twin/train/pick", json={
        "question_id": question["id"], "correct": [first], "best": first,
    })
    assert partial.status_code == 200 and partial.json() == {"example_id": None, "needs_correction": True}

    async def broken_embedding(text: str, user_id: uuid.UUID) -> list[float]:
        raise RuntimeError("no embeddings today")
    monkeypatch.setattr("wi_expert.twin_training.llm.embed", broken_embedding)
    corrected = me.post("/api/me/expert/twin/train/correct", json={
        "question": question["text"], "wrong_answer": "No, wait.", "right_answer": "Call the clinic today.",
        "why": "Ear pain can be urgent.", "origin": "train_pick", "client_id": "correct-1",
        "question_id": question["id"],
    })
    assert corrected.status_code == 200
    body = corrected.json()
    assert body["example_id"] and body["proposed_rule"]
    repeat = me.post("/api/me/expert/twin/train/correct", json={
        "question": question["text"], "right_answer": "Call the clinic today.", "origin": "train_pick",
        "client_id": "correct-1",
    })
    assert repeat.json()["example_id"] == body["example_id"]
    [saved] = live_db.scalars(select(TwinExample).where(TwinExample.request_key == "correct-1"))
    assert saved.embedding is None


@requires_db
def test_pick_with_some_wrong_does_not_require_a_best(live_db, client, training_on):
    expert = _expert(live_db)
    me = _sign(client, live_db.get(User, expert.user_id))
    [question] = _questions(me)[:1]
    answers = me.post("/api/me/expert/twin/train/answers", json={"question_id": question["id"]}).json()["answers"]
    response = me.post("/api/me/expert/twin/train/pick", json={
        "question_id": question["id"], "correct": [answers[0]["id"]],
    })
    assert response.status_code == 200 and response.json() == {"example_id": None, "needs_correction": True}


@requires_db
def test_pick_with_every_answer_wrong_needs_correction(live_db, client, training_on):
    expert = _expert(live_db)
    me = _sign(client, live_db.get(User, expert.user_id))
    [question] = _questions(me)[:1]
    me.post("/api/me/expert/twin/train/answers", json={"question_id": question["id"]})
    response = me.post("/api/me/expert/twin/train/pick", json={"question_id": question["id"]})
    assert response.status_code == 200 and response.json() == {"example_id": None, "needs_correction": True}


@requires_db
def test_the_correction_survives_a_failed_rule_proposal(live_db, client, training_on, monkeypatch):
    expert = _expert(live_db)
    me = _sign(client, live_db.get(User, expert.user_id))

    async def boom(*args, **kwargs):
        raise RuntimeError("model down")
    monkeypatch.setattr(questions, "propose_rule", boom)
    response = me.post("/api/me/expert/twin/train/correct", json={
        "question": "Is it urgent?", "right_answer": "Call today.", "origin": "chat_correct",
        "client_id": "correct-2",
    })
    assert response.status_code == 200
    assert response.json()["proposed_rule"] is None and response.json()["example_id"]
    assert live_db.scalars(select(TwinExample).where(TwinExample.request_key == "correct-2"))


@requires_db
def test_challenge_and_verdict_are_idempotent(live_db, client, training_on):
    expert = _expert(live_db)
    me = _sign(client, live_db.get(User, expert.user_id))
    challenge = me.post("/api/me/expert/twin/train/challenge", json={
        "question": "What do beginners get wrong?", "client_id": "challenge-1",
    })
    assert challenge.status_code == 200
    body = challenge.json()
    assert body["text"] and body["challenge_id"] and body["used_source_ids"] == []

    verdict = me.post("/api/me/expert/twin/train/verdict", json={
        "challenge_id": body["challenge_id"], "client_id": "challenge-1", "ok": True, "stars": 4,
    })
    assert verdict.status_code == 200 and verdict.json()["example_id"]
    again = me.post("/api/me/expert/twin/train/verdict", json={
        "challenge_id": body["challenge_id"], "client_id": "challenge-1", "ok": True,
    })
    assert again.json()["example_id"] == verdict.json()["example_id"]
    examples = me.get("/api/me/expert/twin/knowledge").json()["examples"]
    assert any(e["id"] == verdict.json()["example_id"] and e["kind"] == "approved" and e["stars"] == 4
               for e in examples)


@requires_db
def test_rules_crud_and_another_expert_cannot_touch_them(live_db, client, training_on):
    expert = _expert(live_db)
    first_user = live_db.get(User, expert.user_id)
    me = _sign(client, first_user)
    created = me.post("/api/me/expert/twin/rules", json={"text": "I never recommend specific stocks"})
    assert created.status_code == 201
    rule_id = created.json()["id"]
    patched = me.patch(f"/api/me/expert/twin/rules/{rule_id}", json={"text": "Keep answers short"})
    assert patched.status_code == 200 and patched.json()["text"] == "Keep answers short"

    other_user = live_db.user(name="Other Expert", phone_number="+15550190002")
    live_db.add(Expert(user_id=other_user.id, market="IN", first_name="Other"))
    other = _sign(client, other_user)
    assert other.patch(f"/api/me/expert/twin/rules/{rule_id}", json={"text": "Hijacked"}).status_code == 404
    assert other.delete(f"/api/me/expert/twin/rules/{rule_id}").status_code == 404
    me.cookies.clear()
    sign_in(me, first_user.id)
    assert me.delete(f"/api/me/expert/twin/rules/{rule_id}").status_code == 204


@requires_db
def test_correct_from_a_real_chat_stores_the_message_id(live_db, client, training_on, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    message = live_db.add(ExpertChatMessage(chat_id=world.chat_id, sender="twin", kind="text",
                                            body="An old twin answer", status="done"))
    me = _sign(client, world.expert_user)
    response = me.post("/api/me/expert/twin/train/correct", json={
        "question": "Is it urgent?", "wrong_answer": message.body, "right_answer": "Call today.",
        "origin": "chat_correct", "client_id": "chat-correct-1", "chat_message_id": str(message.id),
    })
    assert response.status_code == 200 and response.json()["example_id"]
    example = live_db.get(TwinExample, uuid.UUID(response.json()["example_id"]))
    assert example.origin == "chat_correct" and example.chat_message_id == message.id
    bad = me.post("/api/me/expert/twin/train/correct", json={
        "question": "Is it urgent?", "right_answer": "Call today.", "origin": "chat_correct",
        "client_id": "chat-correct-2", "chat_message_id": str(uuid.uuid4()),
    })
    assert bad.status_code == 404 and bad.json()["detail"]["code"] == "message_not_found"


@requires_db
def test_the_per_expert_daily_training_budget_is_a_429(live_db, client, training_on):
    expert = _expert(live_db)
    user = live_db.get(User, expert.user_id)
    live_db.add(LLMUsageDaily(day=datetime.now(UTC).date(), user_id=user.id,
                              feature=Feature.EXPERT_TWIN_TRAINING.value, model="test", calls=200))
    me = _sign(client, user)
    response = me.post("/api/me/expert/twin/train/challenge", json={
        "question": "What do beginners get wrong?", "client_id": "budget-1",
    })
    assert response.status_code == 429 and response.json()["detail"]["code"] == "twin_budget"


@requires_db
def test_delete_everything_leaves_only_the_profile(live_db, client, training_on):
    expert = _expert(live_db)
    me = _sign(client, live_db.get(User, expert.user_id))
    source = live_db.add(TwinSource(expert_id=expert.id, kind="link", role="own", status="active",
                                    url="https://example.com", title="My site"))
    live_db.add(TwinLearned(source_id=source.id, text="A point", status="kept", position=0))
    example = live_db.add(TwinExample(expert_id=expert.id, kind="picked", question="q", answer="a",
                                      origin="train_pick"))
    live_db.add(TwinRule(expert_id=expert.id, text="A rule", origin="manual"))
    live_db.add(TwinProfileCard(expert_id=expert.id, text="card", inputs_hash="h"))
    live_db.add(TwinTestRun(expert_id=expert.id, example_id=example.id, status="done", verdict="same"))
    live_db.add(TwinQuestionSet(expert_id=expert.id, questions=[{"id": "q1", "text": "x"}]))
    assert me.get("/api/me/expert/twin/knowledge").json()["count"] >= 2

    assert me.delete("/api/me/expert/twin/knowledge").status_code == 204
    knowledge = me.get("/api/me/expert/twin/knowledge").json()
    assert knowledge["rules"] == [] and knowledge["examples"] == [] and knowledge["sources"] == []
    assert knowledge["count"] == 0 and knowledge["profile"]["profile"]
    assert live_db.get(Expert, expert.id).profile


@requires_db
def test_training_checks_expert_credits_before_generation(live_db, client, training_on, monkeypatch):
    from llm_gateway import credits
    from wi_common.db.models import CreditTransaction, CreditWallet

    monkeypatch.setenv("CREDITS_MODE", "on")
    monkeypatch.setenv("CREDITS_WELCOME", "1")
    monkeypatch.setenv("CREDITS_EXPERT_TOTAL", "2")
    expert = _expert(live_db)
    me = _sign(client, live_db.get(User, expert.user_id))
    calls = []

    async def generate(session, trained):
        req = credits.current()
        calls.append(req.payer)
        session.add(CreditTransaction(user_id=trained.user_id, request_id=req.request_id, kind="call",
                                      cost_usd="0.03", activity="ai"))
        return [{"id": "1", "text": "Example question?"}]

    monkeypatch.setattr(questions, "get_or_create", generate)
    assert len(_questions(me)) == 1
    assert live_db.get(CreditWallet, expert.user_id).balance == 0
    assert me.get("/api/me/expert/twin/train/questions").status_code == 402
    assert calls == [expert.user_id]
