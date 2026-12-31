"""The fixed test set (X09): re-check what the expert approved when things change.

The first ten approved or corrected answers become the fixed test set. When the
expert's sources or rules change, `spawn` answers each question again with the
current twin and a model judge decides whether the new answer still gives the
approved guidance: "same", "drifted" (a change the expert must check) or
"unknown" (the judge failed or hesitated, or the run is in mock mode). Anything
but a clear "drifted" is never shown as a regression. A run left `running` for
more than ten minutes (a restart) becomes `failed`.

The judge and the answers go through the gateway; one run checks at most ten
questions and is skipped when the per-expert daily training budget is spent.
Nothing here logs the question or the answers.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from llm_gateway.clients import acomplete
from llm_gateway.credits import platform_paid
from wi_common.db.models import Expert, TwinExample, TwinTestRun
from wi_common.db.session import db_manager
from wi_expert.config import get_settings
from wi_expert.expert_onboarding.router import fail

from . import budget, examples, llm, questions

logger = logging.getLogger("wi_expert.twin_training.testset")

STALE_AFTER = timedelta(minutes=10)
# One answer (embedding + completion) plus one judge completion.
CALLS_PER_EXAMPLE = 3
TASKS: set[asyncio.Task[None]] = set()

JUDGE_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "twin_test_verdict",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {"verdict": {"type": "string", "enum": ["same", "drifted", "unknown"]}},
            "required": ["verdict"],
            "additionalProperties": False,
        },
    },
}

JUDGE_SYSTEM = (
    "You judge whether an AI twin's new answer still gives the same guidance as the answer its expert "
    "approved. Reply \"same\" when the new answer conveys the approved guidance, even in different words. "
    "Reply \"drifted\" only when it now says something different that would change what the client does or "
    "believes. Reply \"unknown\" when you cannot tell or the new answer is empty; never guess. Reply with "
    "JSON only."
)


def spawn(expert_id: uuid.UUID) -> None:
    """Run the test set in the background; the request never waits for it."""
    if not get_settings().app.expert_twin_training_enabled:
        return
    # Regression checks after an edit are internal background work.
    with platform_paid():
        task = asyncio.create_task(run(expert_id))
    TASKS.add(task)
    task.add_done_callback(_finished)


def _finished(finished: asyncio.Task[None]) -> None:
    TASKS.discard(finished)
    if finished.cancelled():
        return
    try:
        finished.result()
    except Exception:  # noqa: BLE001 - the runs are already saved as failed or stay stale and retried
        logger.exception("twin test: run task failed")


async def _check(run_id: uuid.UUID, expert_id: uuid.UUID, question: str, approved: str) -> None:
    """Answer one test question with the current twin and save its verdict."""
    async with db_manager.session() as session:
        run = await session.get(TwinTestRun, run_id, with_for_update=True)
        expert = await session.get(Expert, expert_id)
        if run is None or run.status != "running" or expert is None:
            return
        try:
            answer, _grounding, _used = await questions.answer_question(session, expert, question, strict=True)
        except Exception as error:  # noqa: BLE001 - a failed answer is not a regression; the type only
            logger.warning("twin test: answer failed",
                           extra={"expert_id": str(expert_id), "error": type(error).__name__})
            run.status = "failed"
            return
        try:
            verdict = await judge(expert, question, approved, answer)
        except Exception as error:  # noqa: BLE001 - the judge failing is "unknown", never "drifted"
            logger.warning("twin test: judge failed",
                           extra={"expert_id": str(expert_id), "error": type(error).__name__})
            verdict = "unknown"
        run.answer, run.verdict, run.status = answer, verdict, "done"


async def run(expert_id: uuid.UUID) -> None:
    """Start one run: a row per test-set question, then check them one by one."""
    async with db_manager.session() as session:
        if not get_settings().app.expert_twin_training_enabled:
            return
        expert = await session.get(Expert, expert_id)
        if expert is None:
            return
        await mark_stale(session, expert_id)
        rows = list((await session.execute(
            select(TwinExample)
            .where(TwinExample.expert_id == expert_id, TwinExample.in_test_set.is_(True))
            .order_by(TwinExample.created_at)
            .limit(examples.TEST_SET_SIZE)
        )).scalars())
        if not rows:
            return
        try:
            # The card rebuild may need one call too; leave room for it.
            await budget.ensure(session, expert.user_id, extra=CALLS_PER_EXAMPLE * len(rows) + 1)
        except HTTPException:
            logger.info("twin test: run skipped, daily budget reached",
                        extra={"expert_id": str(expert_id)})
            return
        runs = [TwinTestRun(expert_id=expert_id, example_id=row.id, status="running",
                            ran_at=datetime.now(UTC)) for row in rows]
        session.add_all(runs)
        await session.flush()
        work = [(run.id, row.question, row.answer) for run, row in zip(runs, rows, strict=True)]
    for run_id, question, approved in work:
        await _check(run_id, expert_id, question, approved)


async def judge(expert: Expert, question: str, approved: str, answer: str) -> str:
    """`same`, `drifted` or `unknown`; only a live model may say `drifted`."""
    if questions.normalize(approved) == questions.normalize(answer):
        return "same"
    if not get_settings().app.expert_twin_live():
        return "unknown"
    user = f"Question:\n{question}\n\nApproved answer:\n{approved}\n\nNew answer:\n{answer}"
    try:
        raw = await acomplete(llm.chat_client(expert.user_id), JUDGE_SYSTEM, user, 100, JUDGE_FORMAT, 0)
        data = json.loads(raw)
    except Exception as error:  # noqa: BLE001 - a failed judge is "unknown", never "drifted"
        logger.warning("twin test: judge call failed",
                       extra={"expert_id": str(expert.id), "error": type(error).__name__})
        return "unknown"
    verdict = data.get("verdict") if isinstance(data, dict) else None
    if isinstance(verdict, str) and verdict in ("same", "drifted", "unknown"):
        return verdict
    return "unknown"


async def mark_stale(session: AsyncSession, expert_id: uuid.UUID) -> None:
    """A run left running after restart (more than ten minutes) becomes failed."""
    cutoff = datetime.now(UTC) - STALE_AFTER
    rows = (await session.execute(
        select(TwinTestRun).where(TwinTestRun.expert_id == expert_id, TwinTestRun.status == "running",
                                  TwinTestRun.ran_at < cutoff)
    )).scalars()
    for row in rows:
        row.status = "failed"


async def pending(session: AsyncSession, expert_id: uuid.UUID) -> list[tuple[TwinTestRun, TwinExample]]:
    """The latest drifted run per test question, newest first."""
    await mark_stale(session, expert_id)
    rows = (await session.execute(
        select(TwinTestRun, TwinExample)
        .join(TwinExample, TwinExample.id == TwinTestRun.example_id)
        .where(TwinTestRun.expert_id == expert_id, TwinTestRun.status == "done",
               TwinTestRun.verdict == "drifted", TwinExample.in_test_set.is_(True))
        .order_by(TwinTestRun.ran_at.desc())
    )).all()
    seen: set[uuid.UUID] = set()
    found: list[tuple[TwinTestRun, TwinExample]] = []
    for run, example in rows:
        if example.id in seen:
            continue
        seen.add(example.id)
        found.append((run, example))
    return found


async def confirm(session: AsyncSession, expert: Expert, run_id: uuid.UUID) -> None:
    """The expert says the new answer is right: it becomes the approved one."""
    run = await session.get(TwinTestRun, run_id, with_for_update=True)
    if run is None or run.expert_id != expert.id:
        fail(404, "test_run_not_found")
    if run.status != "done" or run.verdict != "drifted" or not run.answer:
        fail(409, "test_run_not_pending")
    example = await session.get(TwinExample, run.example_id)
    if example is not None and example.expert_id == expert.id:
        example.answer = run.answer
    await session.delete(run)


async def apply_correction(session: AsyncSession, expert: Expert, run_id: uuid.UUID,
                           right_answer: str, why: str | None) -> None:
    """A correction from the card becomes the approved answer of that question.

    Bookkeeping never blocks the correction (D25): if the run was already
    checked in another tab, the correction is saved anyway.
    """
    run = await session.get(TwinTestRun, run_id, with_for_update=True)
    if run is None or run.expert_id != expert.id:
        return
    if run.status != "done" or run.verdict != "drifted":
        return
    example = await session.get(TwinExample, run.example_id)
    if example is not None and example.expert_id == expert.id:
        example.answer = right_answer
        if why:
            example.explanation = why
    await session.delete(run)
