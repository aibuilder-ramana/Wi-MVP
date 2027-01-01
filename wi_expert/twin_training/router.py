"""/api/me/expert/twin: the expert's training API (X04).

Behind EXPERT_TWIN_TRAINING_ENABLED: off, every route is a 404. The expert is
always the signed-in user's own expert row; no expert_id ever comes from the
body, and every query filters by it. The questions, answers and challenge use
the v2 engine; corrections save the example before any model call.
"""
import logging
import uuid
from typing import Any, cast

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common import credits
from wi_common.db.models import (
    Expert,
    ExpertChat,
    ExpertChatMessage,
    ExpertSource,
    TwinChunk,
    TwinExample,
    TwinLearned,
    TwinProfileCard,
    TwinQuestionSet,
    TwinRule,
    TwinSource,
    TwinTestRun,
    User,
)
from wi_common.db.session import db_manager
from wi_expert.auth import CurrentUser, TrainingUser
from wi_expert.config import get_settings
from wi_expert.expert_onboarding import resume
from wi_expert.expert_onboarding.router import fail

from . import budget, examples, fetch, processing, questions, testset, tokens, youtube
from .schemas import (
    AnswerOut,
    AnswersIn,
    AnswersOut,
    ChallengeIn,
    ChallengeOut,
    ConflictOut,
    CorrectIn,
    CorrectOut,
    ExampleOut,
    Grounding,
    KnowledgeOut,
    LearnedOut,
    PickIn,
    PickOut,
    QuestionOut,
    QuestionsOut,
    RuleIn,
    RuleOut,
    RulePatch,
    SourceCreateIn,
    SourceOut,
    SourceReviewIn,
    TestRunOut,
    TestRunsOut,
    VerdictIn,
    VerdictOut,
)

logger = logging.getLogger("wi_expert.twin_training")


def require_enabled() -> None:
    if not get_settings().app.expert_twin_training_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


def require_sources() -> None:
    if not get_settings().app.expert_twin_sources_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(prefix="/api/me/expert/twin", tags=["expert-twin-training"],
                   dependencies=[Depends(require_enabled)])


async def _expert(session: AsyncSession, user: User) -> Expert:
    expert = (await session.execute(select(Expert).where(Expert.user_id == user.id))).scalar_one_or_none()
    if expert is None:
        fail(404, "no_expert")
    return expert


async def _expert_with_budget(session: AsyncSession, user: User, *, extra: int) -> Expert:
    expert = await _expert(session, user)
    await budget.ensure(session, expert.user_id, extra=extra)
    return expert


def _uuid(raw: str, code: str, status: int = 404) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except ValueError:
        fail(status, code)


def _rule_out(rule: TwinRule) -> RuleOut:
    return RuleOut(id=str(rule.id), text=rule.text, origin=rule.origin,
                   example_id=str(rule.example_id) if rule.example_id else None)


def _example_out(example: TwinExample) -> ExampleOut:
    return ExampleOut(id=str(example.id), kind=example.kind, question=example.question,
                      answer=example.answer, explanation=example.explanation,
                      stars=example.stars, origin=example.origin)


def _source_out(source: TwinSource, learned: list[TwinLearned]) -> SourceOut:
    return SourceOut(
        id=str(source.id), kind=source.kind, role=source.role, url=source.url, title=source.title,
        status=source.status, error=source.error,
        learned=[LearnedOut(id=str(point.id), text=point.text, status=point.status, position=point.position)
                 for point in learned],
    )


async def _learned_for(session: AsyncSession, source_id: uuid.UUID) -> list[TwinLearned]:
    return list((await session.execute(
        select(TwinLearned).where(TwinLearned.source_id == source_id).order_by(TwinLearned.position)
    )).scalars())


async def _knowledge_count(session: AsyncSession, expert_id: uuid.UUID) -> int:
    """The counter of "What it knows": rules + examples + confirmed points."""
    rules = await session.scalar(
        select(func.count()).select_from(TwinRule).where(TwinRule.expert_id == expert_id)
    )
    learned_examples = await session.scalar(
        select(func.count()).select_from(TwinExample).where(TwinExample.expert_id == expert_id)
    )
    kept = await session.scalar(
        select(func.count()).select_from(TwinLearned).join(TwinSource, TwinSource.id == TwinLearned.source_id)
        .where(TwinSource.expert_id == expert_id, TwinLearned.status == "kept")
    )
    return int(rules or 0) + int(learned_examples or 0) + int(kept or 0)


async def _source_of(session: AsyncSession, expert: Expert, source_id: str, *, lock: bool = False) -> TwinSource:
    source = await session.get(TwinSource, _uuid(source_id, "source_not_found"), with_for_update=lock)
    if source is None or source.expert_id != expert.id:
        fail(404, "source_not_found")
    return source


@router.post("/sources", response_model=SourceOut, status_code=201, dependencies=[Depends(require_sources)])
async def create_source(body: SourceCreateIn, user: User = CurrentUser) -> SourceOut:
    try:
        url = fetch.validate(body.url)
    except fetch.UnsafeURL:
        fail(422, "unsafe_url")
    kind = "video" if youtube.video_id(url) else "link"
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        await budget.ensure_sources(session, expert.id)
        await credits.start(user.id, "expert")
        source = TwinSource(expert_id=expert.id, kind=kind, role=body.role, url=url, status="reading")
        session.add(source)
        await session.flush()
        result = _source_out(source, [])
        source_id = source.id
    processing.spawn(source_id)
    return result


@router.post("/sources/file", response_model=SourceOut, status_code=201, dependencies=[Depends(require_sources)])
async def create_source_file(role: str = Form(...),  # noqa: B008
                             file: UploadFile = File(...),  # noqa: B008
                             user: User = CurrentUser) -> SourceOut:
    if role not in ("own", "reference"):
        fail(422, "validation")
    data = await file.read()
    if len(data) > resume.MAX_UPLOAD_BYTES:
        fail(413, "file_too_large")
    try:
        _, text = resume.extract_text(data)
    except resume.UnsupportedFile:
        fail(415, "unsupported_file")
    except resume.NoText:
        fail(422, "no_text")
    title = (file.filename or "File")[:500]
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        await budget.ensure_sources(session, expert.id)
        await credits.start(user.id, "expert")
        source = TwinSource(expert_id=expert.id, kind="file", role=role, title=title, status="reading")
        session.add(source)
        await session.flush()
        result = _source_out(source, [])
        source_id = source.id
    processing.spawn(source_id, text=text, title=title)
    return result


@router.get("/sources/{source_id}", response_model=SourceOut, dependencies=[Depends(require_sources)])
async def get_source(source_id: str, user: User = CurrentUser) -> SourceOut:
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        await processing.mark_stale(session, expert.id)
        source = await _source_of(session, expert, source_id)
        return _source_out(source, await _learned_for(session, source.id))


@router.post("/sources/{source_id}/review", response_model=SourceOut, dependencies=[Depends(require_sources)])
async def review_source(source_id: str, body: SourceReviewIn, user: User = CurrentUser) -> SourceOut:
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        source = await _source_of(session, expert, source_id, lock=True)
        if source.status not in ("review", "active"):
            fail(409, "source_not_ready")
        points = await _learned_for(session, source.id)
        by_id = {str(point.id): point for point in points}
        kept = {_uuid(raw, "validation", status=422) for raw in body.kept}
        dropped = {_uuid(raw, "validation", status=422) for raw in body.dropped}
        if not (kept | dropped) <= {point.id for point in points} or kept & dropped:
            fail(422, "validation")
        for point in points:
            if point.id in kept:
                point.status = "kept"
            elif point.id in dropped:
                point.status = "dropped"
        source.status, source.error = "active", None
        await session.flush()
        expert_id = expert.id
        result = _source_out(source, points)
    # The source is active now: the fixed test set checks what changed.
    testset.spawn(expert_id)
    return result


@router.post("/sources/{source_id}/retry", response_model=SourceOut, dependencies=[Depends(require_sources)])
async def retry_source(source_id: str, user: User = CurrentUser) -> SourceOut:
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        source = await _source_of(session, expert, source_id, lock=True)
        if source.kind == "file":
            fail(422, "reupload")
        if source.status == "reading":
            fail(409, "reading")
        await budget.ensure_sources(session, expert.id)
        await credits.start(user.id, "expert")
        await session.execute(delete(TwinLearned).where(TwinLearned.source_id == source.id))
        await session.execute(delete(TwinChunk).where(TwinChunk.source_id == source.id))
        source.status, source.error = "reading", None
        await session.flush()
        result = _source_out(source, [])
        source_id_value = source.id
    processing.spawn(source_id_value)
    return result


@router.delete("/sources/{source_id}", status_code=204, dependencies=[Depends(require_sources)])
async def delete_source(source_id: str, user: User = CurrentUser) -> Response:
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        source = await _source_of(session, expert, source_id, lock=True)
        await session.delete(source)
        expert_id = expert.id
    testset.spawn(expert_id)
    return Response(status_code=204)


@router.get("/train/questions", response_model=QuestionsOut)
async def train_questions(user: User = TrainingUser) -> QuestionsOut:
    async with db_manager.session() as session:
        expert = await _expert_with_budget(session, user, extra=8)
        items = await questions.get_or_create(session, expert)
        count = await _knowledge_count(session, expert.id)
    return QuestionsOut(questions=[QuestionOut(id=item["id"], text=item["text"]) for item in items],
                        count=count)


@router.post("/train/answers", response_model=AnswersOut)
async def train_answers(body: AnswersIn, user: User = TrainingUser) -> AnswersOut:
    async with db_manager.session() as session:
        expert = await _expert_with_budget(session, user, extra=8)
        answers = await questions.answers_for(session, expert, body.question_id)
    if answers is None:
        fail(409, "question_expired")
    return AnswersOut(answers=[AnswerOut(id=item["id"], text=item["text"],
                                                grounding=cast(Grounding, item["grounding"]))
                               for item in answers])


@router.post("/train/pick", response_model=PickOut)
async def train_pick(body: PickIn, user: User = TrainingUser) -> PickOut:
    async with db_manager.session() as session:
        expert = await _expert_with_budget(session, user, extra=1)
        existing = (await session.execute(
            select(TwinExample).where(TwinExample.expert_id == expert.id, TwinExample.request_key == body.question_id)
        )).scalar_one_or_none()
        if existing is not None:
            return PickOut(example_id=str(existing.id), needs_correction=False)

        found = await questions.find(session, expert.id, body.question_id)
        if found is None:
            fail(409, "question_expired")
        _, item = found
        stored = {answer["id"]: answer for answer in item.get("answers", []) if isinstance(answer, dict)}
        if not stored:
            fail(409, "answers_not_ready")
        if any(answer_id not in stored for answer_id in body.correct) or len(set(body.correct)) != len(body.correct):
            fail(422, "validation")
        if not body.correct:
            await questions.delete_set(session, expert.id)
            return PickOut(example_id=None, needs_correction=True)
        if len(set(body.correct)) < len(stored):
            await questions.delete_set(session, expert.id)
            return PickOut(example_id=None, needs_correction=True)
        if body.best is None or body.best not in body.correct:
            fail(422, "validation")

        example, _ = await examples.save(
            session, expert, kind="picked", question=str(item["text"]), answer=stored[body.best]["text"],
            origin="train_pick", request_key=body.question_id,
        )
        await questions.delete_set(session, expert.id)
        return PickOut(example_id=str(example.id), needs_correction=False)


@router.post("/train/challenge", response_model=ChallengeOut)
async def train_challenge(body: ChallengeIn, user: User = TrainingUser) -> ChallengeOut:
    async with db_manager.session() as session:
        expert = await _expert_with_budget(session, user, extra=2)
        text, grounding, used = await questions.answer_question(session, expert, body.question)
        token = tokens.sign(expert.id, body.question, text, grounding, used)
    return ChallengeOut(challenge_id=token, question=body.question, text=text,
                        grounding=cast(Grounding, grounding), used_source_ids=used)


@router.post("/train/verdict", response_model=VerdictOut)
async def train_verdict(body: VerdictIn, user: User = TrainingUser) -> VerdictOut:
    async with db_manager.session() as session:
        expert = await _expert_with_budget(session, user, extra=1)
        existing = (await session.execute(
            select(TwinExample).where(TwinExample.expert_id == expert.id, TwinExample.request_key == body.client_id)
        )).scalar_one_or_none()
        if existing is not None:
            return VerdictOut(example_id=str(existing.id), needs_correction=False)
        if not body.ok:
            return VerdictOut(example_id=None, needs_correction=True)
        data = tokens.read(body.challenge_id, expert.id)
        if data is None:
            fail(422, "challenge_invalid")
        example, _ = await examples.save(
            session, expert, kind="approved", question=data["question"], answer=data["answer"],
            origin="train_challenge", request_key=body.client_id, stars=body.stars,
        )
        return VerdictOut(example_id=str(example.id), needs_correction=False)


@router.post("/train/correct", response_model=CorrectOut)
async def train_correct(body: CorrectIn, user: User = TrainingUser) -> CorrectOut:
    async with db_manager.session() as session:
        expert = await _expert_with_budget(session, user, extra=3)
        test_run_id = _uuid(body.test_run_id, "test_run_not_found") if body.test_run_id else None
        existing = (await session.execute(
            select(TwinExample).where(TwinExample.expert_id == expert.id, TwinExample.request_key == body.client_id)
        )).scalar_one_or_none()
        if existing is not None:
            # A retry after the first request already saved everything.
            if test_run_id is not None:
                await testset.apply_correction(session, expert, test_run_id, body.right_answer, body.why)
            return CorrectOut(example_id=str(existing.id), proposed_rule=None, conflicts=[])

        chat_message_id = None
        if body.chat_message_id:
            chat_message_id = _uuid(body.chat_message_id, "validation", status=422)
            owned = await session.scalar(
                select(ExpertChatMessage.id).join(ExpertChat, ExpertChat.id == ExpertChatMessage.chat_id)
                .where(ExpertChatMessage.id == chat_message_id, ExpertChat.expert_id == expert.id)
            )
            if owned is None:
                fail(404, "message_not_found")

        example, created = await examples.save(
            session, expert, kind="corrected", question=body.question, answer=body.right_answer,
            explanation=body.why, origin=body.origin, request_key=body.client_id,
            chat_message_id=chat_message_id,
            # A drift correction updates the existing test question; it is not a
            # second entry for the same question.
            add_to_test_set=test_run_id is None,
        )
        if not created:
            return CorrectOut(example_id=str(example.id), proposed_rule=None, conflicts=[])
        if test_run_id is not None:
            await testset.apply_correction(session, expert, test_run_id, body.right_answer, body.why)
        try:
            rule, conflicts = await questions.propose_rule(
                session, expert, body.question, body.right_answer, body.why, body.wrong_answer)
        except Exception as error:  # noqa: BLE001 - the example is already saved; a rule can be retried
            logger.warning("twin training: rule proposal failed",
                           extra={"expert_id": str(expert.id), "error": type(error).__name__})
            rule, conflicts = None, []
        if body.question_id:
            set_row = await session.get(TwinQuestionSet, expert.id)
            if set_row is not None and any(item.get("id") == body.question_id for item in set_row.questions):
                await questions.delete_set(session, expert.id)
        return CorrectOut(example_id=str(example.id), proposed_rule=rule,
                          conflicts=[ConflictOut(**conflict) for conflict in conflicts])


@router.post("/rules", response_model=RuleOut, status_code=201)
async def create_rule(body: RuleIn, user: User = CurrentUser) -> RuleOut:
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        example_id = None
        if body.example_id:
            example_id = _uuid(body.example_id, "example_not_found")
            example = await session.get(TwinExample, example_id)
            if example is None or example.expert_id != expert.id:
                fail(404, "example_not_found")
        rule = TwinRule(expert_id=expert.id, text=body.text,
                        origin="from_correction" if example_id else "manual", example_id=example_id)
        session.add(rule)
        await session.flush()
        expert_id = expert.id
        result = _rule_out(rule)
    testset.spawn(expert_id)
    return result


@router.patch("/rules/{rule_id}", response_model=RuleOut)
async def update_rule(rule_id: str, body: RulePatch, user: User = CurrentUser) -> RuleOut:
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        rule = await session.get(TwinRule, _uuid(rule_id, "rule_not_found"))
        if rule is None or rule.expert_id != expert.id:
            fail(404, "rule_not_found")
        rule.text = body.text
        await session.flush()
        expert_id = expert.id
        result = _rule_out(rule)
    testset.spawn(expert_id)
    return result


@router.delete("/rules/{rule_id}", status_code=204)
async def delete_rule(rule_id: str, user: User = CurrentUser) -> Response:
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        rule = await session.get(TwinRule, _uuid(rule_id, "rule_not_found"))
        if rule is None or rule.expert_id != expert.id:
            fail(404, "rule_not_found")
        await session.delete(rule)
        expert_id = expert.id
    testset.spawn(expert_id)
    return Response(status_code=204)


@router.get("/test", response_model=TestRunsOut)
async def test_runs(user: User = CurrentUser) -> TestRunsOut:
    """The drifted answers of the fixed test set that the expert has not checked."""
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        rows = await testset.pending(session, expert.id)
        return TestRunsOut(runs=[
            TestRunOut(id=str(run.id), example_id=str(example.id), question=example.question,
                       approved_answer=example.answer, answer=run.answer or "", ran_at=run.ran_at)
            for run, example in rows
        ])


@router.post("/test/{run_id}/confirm", status_code=204)
async def confirm_test_run(run_id: str, user: User = CurrentUser) -> Response:
    """The new answer is right: it becomes the approved answer and the card goes."""
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        await testset.confirm(session, expert, _uuid(run_id, "test_run_not_found"))
    return Response(status_code=204)


@router.get("/knowledge", response_model=KnowledgeOut)
async def knowledge(user: User = CurrentUser) -> KnowledgeOut:
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        await processing.mark_stale(session, expert.id)
        rules = list((await session.execute(
            select(TwinRule).where(TwinRule.expert_id == expert.id).order_by(TwinRule.created_at)
        )).scalars())
        examples_rows = list((await session.execute(
            select(TwinExample).where(TwinExample.expert_id == expert.id).order_by(TwinExample.created_at.desc())
        )).scalars())
        sources = list((await session.execute(
            select(TwinSource).where(TwinSource.expert_id == expert.id).order_by(TwinSource.created_at)
        )).scalars())
        learned = list((await session.execute(
            select(TwinLearned).join(TwinSource, TwinSource.id == TwinLearned.source_id)
            .where(TwinSource.expert_id == expert.id).order_by(TwinLearned.position)
        )).scalars())
        by_source: dict[uuid.UUID, list[LearnedOut]] = {}
        for point in learned:
            by_source.setdefault(point.source_id, []).append(
                LearnedOut(id=str(point.id), text=point.text, status=point.status, position=point.position))
        count = await _knowledge_count(session, expert.id)
        source = await session.get(ExpertSource, expert.id)
        profile: dict[str, Any] = {"profile": expert.profile or {},
                                   "about_you": (expert.about_you or {}).get("answer")}
        if source is not None:
            profile["source"] = {"kind": source.kind, "file_name": source.file_name,
                                 "linkedin_url": source.linkedin_url}

    return KnowledgeOut(
        rules=[_rule_out(rule) for rule in rules],
        examples=[_example_out(example) for example in examples_rows],
        sources=[SourceOut(id=str(source_row.id), kind=source_row.kind, role=source_row.role,
                           url=source_row.url, title=source_row.title, status=source_row.status,
                           error=source_row.error, learned=by_source.get(source_row.id, []))
                 for source_row in sources],
        profile=profile,
        count=count,
    )


@router.delete("/knowledge", status_code=204)
async def delete_knowledge(user: User = CurrentUser) -> Response:
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        await session.execute(delete(TwinTestRun).where(TwinTestRun.expert_id == expert.id))
        await session.execute(delete(TwinRule).where(TwinRule.expert_id == expert.id))
        await session.execute(delete(TwinExample).where(TwinExample.expert_id == expert.id))
        await session.execute(delete(TwinSource).where(TwinSource.expert_id == expert.id))
        await session.execute(delete(TwinProfileCard).where(TwinProfileCard.expert_id == expert.id))
        await session.execute(delete(TwinQuestionSet).where(TwinQuestionSet.expert_id == expert.id))
    return Response(status_code=204)
