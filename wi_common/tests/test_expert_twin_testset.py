"""The fixed test set (X09): membership, runs on rule/source changes, the
model judge, the card's confirm/correct, stale runs, budget and delete-all.

Mock model and embeddings (no OpenAI call); the judge is faked in the tests
that need a verdict.
"""
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from llm_gateway.usage import Feature
from wi_common.db.models import (
    Expert,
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
from wi_common.tests.test_expert_chats_open import _seed
from wi_common.tests.test_web_live_db import client, live_db, requires_db, run, sign_in  # noqa: F401 - fixtures
from wi_web_service.config import get_settings
from wi_web_service.twin_training import examples, testset

pytestmark = pytest.mark.skipif(not os.environ.get("NUDGES_TEST_DATABASE_URL"),
                                reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")


@pytest.fixture
def training_on(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_training_enabled", True)
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "mock")


@pytest.fixture
def sources_on(training_on, monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_sources_enabled", True)


def _expert(live_db) -> Expert:
    return live_db.get(Expert, _seed(live_db))


def _sign(client, user: User):
    client.cookies.clear()
    return sign_in(client, user.id)


def _test_example(live_db, expert: Expert, question: str = "Is it urgent?",
                  answer: str = "Call the clinic today.") -> TwinExample:
    return live_db.add(TwinExample(expert_id=expert.id, kind="approved", question=question, answer=answer,
                                   origin="train_challenge", in_test_set=True))


@requires_db
def test_the_first_ten_approved_or_corrected_enter_the_fixed_set(live_db, training_on):
    expert = _expert(live_db)

    async def save_all() -> None:
        async with live_db.factory() as session:
            row = await session.get(Expert, expert.id)
            for index in range(10):
                await examples.save(session, row, kind="approved", question=f"q{index}", answer=f"a{index}",
                                    origin="train_challenge", request_key=f"approved-{index}")
            await examples.save(session, row, kind="corrected", question="q10", answer="a10",
                                origin="train_pick", request_key="corrected-10")
            await examples.save(session, row, kind="picked", question="q11", answer="a11",
                                origin="train_pick", request_key="picked-11")
            await session.commit()

    run(save_all())
    rows = live_db.scalars(select(TwinExample))
    approved = [row for row in rows if row.kind == "approved"]
    corrected = [row for row in rows if row.kind == "corrected"]
    picked = [row for row in rows if row.kind == "picked"]
    assert len(approved) == 10 and all(row.in_test_set for row in approved)
    assert [row.in_test_set for row in corrected] == [False]
    assert [row.in_test_set for row in picked] == [False]


@requires_db
def test_rule_and_source_changes_spawn_a_run(live_db, client, sources_on, twin_test_runs):
    expert = _expert(live_db)
    me = _sign(client, live_db.get(User, expert.user_id))

    created = me.post("/api/me/expert/twin/rules", json={"text": "Keep answers short"})
    assert created.status_code == 201 and twin_test_runs == [expert.id]
    rule_id = created.json()["id"]
    twin_test_runs.clear()
    assert me.patch(f"/api/me/expert/twin/rules/{rule_id}", json={"text": "Answer in two lines"}).status_code == 200
    assert twin_test_runs == [expert.id]
    twin_test_runs.clear()
    assert me.delete(f"/api/me/expert/twin/rules/{rule_id}").status_code == 204
    assert twin_test_runs == [expert.id]

    source = live_db.add(TwinSource(expert_id=expert.id, kind="link", role="own", status="review",
                                    url="https://example.com", title="My site"))
    point = live_db.add(TwinLearned(source_id=source.id, text="A point", status="pending", position=0))
    twin_test_runs.clear()
    reviewed = me.post(f"/api/me/expert/twin/sources/{source.id}/review", json={
        "kept": [str(point.id)], "dropped": [],
    })
    assert reviewed.status_code == 200 and twin_test_runs == [expert.id]
    twin_test_runs.clear()
    assert me.delete(f"/api/me/expert/twin/sources/{source.id}").status_code == 204
    assert twin_test_runs == [expert.id]


@requires_db
def test_a_rule_change_that_worsens_an_answer_shows_the_card(live_db, client, training_on, monkeypatch,
                                                             twin_test_runs):
    expert = _expert(live_db)
    example = _test_example(live_db, expert)
    me = _sign(client, live_db.get(User, expert.user_id))
    assert me.post("/api/me/expert/twin/rules", json={"text": "Answer in one line"}).status_code == 201
    assert twin_test_runs == [expert.id]

    async def fake_answer(session, expert_row, question, *, strict=False):
        return "Wait a few days and see.", "general", []

    async def fake_judge(expert_row, question, approved, answer):
        return "drifted"

    monkeypatch.setattr(testset.questions, "answer_question", fake_answer)
    monkeypatch.setattr(testset, "judge", fake_judge)
    run(testset.run(expert.id))

    [saved] = live_db.scalars(select(TwinTestRun))
    assert saved.status == "done" and saved.verdict == "drifted" and saved.answer == "Wait a few days and see."

    card = me.get("/api/me/expert/twin/test").json()["runs"]
    assert len(card) == 1
    assert card[0]["id"] == str(saved.id) and card[0]["example_id"] == str(example.id)
    assert card[0]["question"] == "Is it urgent?" and card[0]["approved_answer"] == "Call the clinic today."
    assert card[0]["answer"] == "Wait a few days and see."

    assert me.post(f"/api/me/expert/twin/test/{saved.id}/confirm").status_code == 204
    assert me.get("/api/me/expert/twin/test").json()["runs"] == []
    assert live_db.get(TwinExample, example.id).answer == "Wait a few days and see."
    assert live_db.scalars(select(TwinTestRun)) == []


@requires_db
def test_a_correction_from_the_card_updates_the_approved_answer(live_db, client, training_on):
    expert = _expert(live_db)
    example = _test_example(live_db, expert)
    drifted = live_db.add(TwinTestRun(expert_id=expert.id, example_id=example.id, answer="Wait.",
                                      verdict="drifted", status="done"))
    me = _sign(client, live_db.get(User, expert.user_id))
    response = me.post("/api/me/expert/twin/train/correct", json={
        "question": example.question, "wrong_answer": "Wait.", "right_answer": "Call the clinic today.",
        "why": "Ear pain can be urgent.", "origin": "train_challenge", "client_id": "drift-correct-1",
        "test_run_id": str(drifted.id),
    })
    assert response.status_code == 200 and response.json()["example_id"]
    assert live_db.get(TwinTestRun, drifted.id) is None
    updated = live_db.get(TwinExample, example.id)
    assert updated.answer == "Call the clinic today." and updated.explanation == "Ear pain can be urgent."
    # The correction is teaching, but the question already is in the fixed set.
    corrected = live_db.scalars(select(TwinExample).where(TwinExample.kind == "corrected"))
    assert len(corrected) == 1 and corrected[0].in_test_set is False


@requires_db
def test_runs_are_scoped_to_the_expert(live_db, client, training_on):
    expert = _expert(live_db)
    example = _test_example(live_db, expert)
    drifted = live_db.add(TwinTestRun(expert_id=expert.id, example_id=example.id, answer="Wait.",
                                      verdict="drifted", status="done"))
    other_user = live_db.user(name="Other Expert", phone_number="+15550190003")
    live_db.add(Expert(user_id=other_user.id, market="IN", first_name="Other"))
    other = _sign(client, other_user)
    assert other.get("/api/me/expert/twin/test").json()["runs"] == []
    assert other.post(f"/api/me/expert/twin/test/{drifted.id}/confirm").status_code == 404
    assert live_db.get(TwinTestRun, drifted.id) is not None


@requires_db
def test_the_judge_never_says_drifted_without_a_live_model(live_db, training_on):
    expert = _expert(live_db)
    assert run(testset.judge(expert, "Is it urgent?", "Call today.", "Call today.")) == "same"
    assert run(testset.judge(expert, "Is it urgent?", "Call today.", "Wait.")) == "unknown"


@requires_db
def test_the_judge_reads_the_model_verdict_and_defaults_to_unknown(live_db, monkeypatch):
    expert = _expert(live_db)
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "live")

    async def drifted(*args, **kwargs):
        return '{"verdict": "drifted"}'

    monkeypatch.setattr(testset, "acomplete", drifted)
    assert run(testset.judge(expert, "Is it urgent?", "Call today.", "Wait.")) == "drifted"

    async def unsure(*args, **kwargs):
        return '{"verdict": "unknown"}'

    monkeypatch.setattr(testset, "acomplete", unsure)
    assert run(testset.judge(expert, "Is it urgent?", "Call today.", "Wait.")) == "unknown"

    async def broken(*args, **kwargs):
        raise RuntimeError("model down")

    monkeypatch.setattr(testset, "acomplete", broken)
    assert run(testset.judge(expert, "Is it urgent?", "Call today.", "Wait.")) == "unknown"


@requires_db
def test_a_stale_running_run_becomes_failed(live_db, training_on):
    expert = _expert(live_db)
    example = _test_example(live_db, expert)
    stale = live_db.add(TwinTestRun(expert_id=expert.id, example_id=example.id, status="running",
                                    ran_at=datetime.now(UTC) - timedelta(minutes=11)))

    async def mark() -> None:
        async with live_db.factory() as session:
            await testset.mark_stale(session, expert.id)
            await session.commit()

    run(mark())
    assert live_db.get(TwinTestRun, stale.id).status == "failed"


@requires_db
def test_a_spent_budget_skips_the_run(live_db, training_on):
    expert = _expert(live_db)
    _test_example(live_db, expert)
    live_db.add(LLMUsageDaily(day=datetime.now(UTC).date(), user_id=expert.user_id,
                              feature=Feature.EXPERT_TWIN_TRAINING.value, model="test", calls=200))
    run(testset.run(expert.id))
    assert live_db.scalars(select(TwinTestRun)) == []


@requires_db
def test_delete_everything_also_removes_the_fixed_set_and_its_runs(live_db, client, training_on):
    expert = _expert(live_db)
    example = _test_example(live_db, expert)
    source = live_db.add(TwinSource(expert_id=expert.id, kind="link", role="own", status="active",
                                    url="https://example.com", title="My site"))
    live_db.add(TwinLearned(source_id=source.id, text="A point", status="kept", position=0))
    live_db.add(TwinRule(expert_id=expert.id, text="A rule", origin="manual"))
    live_db.add(TwinProfileCard(expert_id=expert.id, text="card", inputs_hash="h"))
    live_db.add(TwinTestRun(expert_id=expert.id, example_id=example.id, status="running"))
    live_db.add(TwinQuestionSet(expert_id=expert.id, questions=[{"id": "q1", "text": "x"}]))
    me = _sign(client, live_db.get(User, expert.user_id))
    assert me.delete("/api/me/expert/twin/knowledge").status_code == 204
    assert live_db.scalars(select(TwinTestRun)) == []
    assert live_db.scalars(select(TwinExample)) == []
    assert live_db.get(Expert, expert.id).profile
    assert live_db.scalars(select(func.count()).select_from(TwinSource))[0] == 0


@requires_db
def test_the_training_counter_lands_on_the_twin_tab(live_db, client, training_on):
    expert = _expert(live_db)
    live_db.add(TwinRule(expert_id=expert.id, text="A rule", origin="manual"))
    live_db.add(TwinExample(expert_id=expert.id, kind="picked", question="q", answer="a", origin="train_pick"))
    source = live_db.add(TwinSource(expert_id=expert.id, kind="file", role="own", status="active", title="Notes"))
    live_db.add(TwinLearned(source_id=source.id, text="A point", status="kept", position=0))
    me = _sign(client, live_db.get(User, expert.user_id))
    assert me.get("/api/me/expert/twin/train/questions").json()["count"] == 3
    assert me.get("/api/me/expert/twin/knowledge").json()["count"] == 3
