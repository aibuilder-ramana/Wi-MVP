"""/api/me/expert/twin: the expert's training API (X04).

Behind EXPERT_TWIN_TRAINING_ENABLED: off, every route is a 404. The expert is
always the signed-in user's own expert row; no expert_id ever comes from the
body, and every query filters by it. The questions, answers and challenge use
the v2 engine; corrections save the example before any model call.
"""
import logging
import uuid
from typing import Any, cast

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import (
    Expert,
    ExpertChat,
    ExpertChatMessage,
    ExpertSource,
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
from wi_web_service.auth.session import CurrentUser
from wi_web_service.config import get_settings
from wi_web_service.expert_onboarding.router import fail

from . import budget, examples, questions, tokens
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
    SourceOut,
    VerdictIn,
    VerdictOut,
)

logger = logging.getLogger("wi_web_service.twin_training")


def require_enabled() -> None:
    if not get_settings().app.expert_twin_training_enabled:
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


@router.get("/train/questions", response_model=QuestionsOut)
async def train_questions(user: User = CurrentUser) -> QuestionsOut:
    async with db_manager.session() as session:
        expert = await _expert_with_budget(session, user, extra=8)
        items = await questions.get_or_create(session, expert)
    return QuestionsOut(questions=[QuestionOut(id=item["id"], text=item["text"]) for item in items])


@router.post("/train/answers", response_model=AnswersOut)
async def train_answers(body: AnswersIn, user: User = CurrentUser) -> AnswersOut:
    async with db_manager.session() as session:
        expert = await _expert_with_budget(session, user, extra=8)
        answers = await questions.answers_for(session, expert, body.question_id)
    if answers is None:
        fail(409, "question_expired")
    return AnswersOut(answers=[AnswerOut(id=item["id"], text=item["text"],
                                                grounding=cast(Grounding, item["grounding"]))
                               for item in answers])


@router.post("/train/pick", response_model=PickOut)
async def train_pick(body: PickIn, user: User = CurrentUser) -> PickOut:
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
async def train_challenge(body: ChallengeIn, user: User = CurrentUser) -> ChallengeOut:
    async with db_manager.session() as session:
        expert = await _expert_with_budget(session, user, extra=2)
        text, grounding, used = await questions.answer_question(session, expert, body.question)
        token = tokens.sign(expert.id, body.question, text, grounding, used)
    return ChallengeOut(challenge_id=token, question=body.question, text=text,
                        grounding=cast(Grounding, grounding), used_source_ids=used)


@router.post("/train/verdict", response_model=VerdictOut)
async def train_verdict(body: VerdictIn, user: User = CurrentUser) -> VerdictOut:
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
async def train_correct(body: CorrectIn, user: User = CurrentUser) -> CorrectOut:
    async with db_manager.session() as session:
        expert = await _expert_with_budget(session, user, extra=3)
        existing = (await session.execute(
            select(TwinExample).where(TwinExample.expert_id == expert.id, TwinExample.request_key == body.client_id)
        )).scalar_one_or_none()
        if existing is not None:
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
        )
        if not created:
            return CorrectOut(example_id=str(example.id), proposed_rule=None, conflicts=[])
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
        return _rule_out(rule)


@router.patch("/rules/{rule_id}", response_model=RuleOut)
async def update_rule(rule_id: str, body: RulePatch, user: User = CurrentUser) -> RuleOut:
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        rule = await session.get(TwinRule, _uuid(rule_id, "rule_not_found"))
        if rule is None or rule.expert_id != expert.id:
            fail(404, "rule_not_found")
        rule.text = body.text
        await session.flush()
        return _rule_out(rule)


@router.delete("/rules/{rule_id}", status_code=204)
async def delete_rule(rule_id: str, user: User = CurrentUser) -> Response:
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        rule = await session.get(TwinRule, _uuid(rule_id, "rule_not_found"))
        if rule is None or rule.expert_id != expert.id:
            fail(404, "rule_not_found")
        await session.delete(rule)
    return Response(status_code=204)


@router.get("/knowledge", response_model=KnowledgeOut)
async def knowledge(user: User = CurrentUser) -> KnowledgeOut:
    async with db_manager.session() as session:
        expert = await _expert(session, user)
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
        kept = await session.scalar(
            select(func.count()).select_from(TwinLearned).join(TwinSource, TwinSource.id == TwinLearned.source_id)
            .where(TwinSource.expert_id == expert.id, TwinLearned.status == "kept")
        )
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
                           learned=by_source.get(source_row.id, [])) for source_row in sources],
        profile=profile,
        count=len(rules) + len(examples_rows) + int(kept or 0),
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
