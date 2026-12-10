"""The Twin's "To teach" list (N05): what the expert should look at now.

Three sources, in this order: questions the twin could not answer (and the
expert has not corrected or dismissed), sources in review with points waiting,
and drifted answers of the fixed test set. The count is the total; the list
shows at most three. No message text is ever logged.
"""
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import (
    ExpertChat,
    ExpertChatMessage,
    TwinExample,
    TwinLearned,
    TwinSource,
    User,
)
from wi_web_service.twin_training import testset


@dataclass
class ToTeachItem:
    id: str
    kind: Literal["question", "source", "changed"]
    question: str | None = None
    wrong_answer: str | None = None
    first_name: str | None = None
    chat_id: str | None = None
    source_id: str | None = None
    source_title: str | None = None
    pending_points: int | None = None
    test_run_id: str | None = None
    example_id: str | None = None
    approved_answer: str | None = None
    answer: str | None = None
    ran_at: str | None = None


def _first_name(name: str | None) -> str:
    words = (name or "").split()
    return words[0] if words else "Wi user"


def _questions_query(expert_id: uuid.UUID) -> Any:
    m, c = ExpertChatMessage, ExpertChat
    corrected = select(TwinExample.id).where(
        TwinExample.chat_message_id == m.id, TwinExample.origin == "chat_correct",
    ).exists()
    return (
        select(m, User.name)
        .join(c, c.id == m.chat_id)
        .join(User, User.id == c.user_id)
        .where(
            c.expert_id == expert_id,
            m.sender == "twin",
            m.kind == "text",
            m.status == "done",
            m.meta["cannot_answer"].astext == "true",
            m.meta["teach_dismissed_at"].astext.is_(None),
            ~corrected,
        )
    )


async def _question_items(session: AsyncSession, expert_id: uuid.UUID, limit: int) -> list[ToTeachItem]:
    rows = (await session.execute(
        _questions_query(expert_id).order_by(ExpertChatMessage.created_at.desc()).limit(limit)
    )).all()
    items: list[ToTeachItem] = []
    for message, user_name in rows:
        question = (await session.execute(
            select(ExpertChatMessage.body)
            .where(
                ExpertChatMessage.chat_id == message.chat_id,
                ExpertChatMessage.sender == "user",
                ExpertChatMessage.kind == "text",
                ExpertChatMessage.seq < message.seq,
            )
            .order_by(ExpertChatMessage.seq.desc())
            .limit(1)
        )).scalar_one_or_none()
        if not question:
            continue
        items.append(ToTeachItem(
            id=str(message.id), kind="question", question=question, wrong_answer=message.body,
            first_name=_first_name(user_name), chat_id=str(message.chat_id),
        ))
    return items


async def _question_count(session: AsyncSession, expert_id: uuid.UUID) -> int:
    m, c = ExpertChatMessage, ExpertChat
    corrected = select(TwinExample.id).where(
        TwinExample.chat_message_id == m.id, TwinExample.origin == "chat_correct",
    ).exists()
    return (await session.execute(
        select(func.count()).select_from(m).join(c, c.id == m.chat_id).where(
            c.expert_id == expert_id,
            m.sender == "twin",
            m.kind == "text",
            m.status == "done",
            m.meta["cannot_answer"].astext == "true",
            m.meta["teach_dismissed_at"].astext.is_(None),
            ~corrected,
        )
    )).scalar_one()


async def _source_rows(
        session: AsyncSession, expert_id: uuid.UUID, limit: int | None = None,
) -> list[Any]:
    query = (
        select(TwinSource, func.count(TwinLearned.id))
        .join(TwinLearned, TwinLearned.source_id == TwinSource.id)
        .where(
            TwinSource.expert_id == expert_id,
            TwinSource.status == "review",
            TwinLearned.status == "pending",
        )
        .group_by(TwinSource.id)
        .order_by(TwinSource.created_at.desc())
    )
    if limit is not None:
        query = query.limit(limit)
    return list((await session.execute(query)).all())


async def _changed_items(session: AsyncSession, expert_id: uuid.UUID, limit: int) -> list[ToTeachItem]:
    rows = (await testset.pending(session, expert_id))[:limit]
    return [
        ToTeachItem(
            id=str(run.id), kind="changed", question=example.question, test_run_id=str(run.id),
            chat_id=None, example_id=str(example.id), approved_answer=example.answer,
            answer=run.answer, ran_at=run.ran_at.isoformat(),
        )
        for run, example in rows
    ]


async def count(session: AsyncSession, expert_id: uuid.UUID) -> int:
    """The badge: every pending question, source and changed answer."""
    questions = await _question_count(session, expert_id)
    sources = (await session.execute(
        select(func.count(func.distinct(TwinSource.id)))
        .join(TwinLearned, TwinLearned.source_id == TwinSource.id)
        .where(
            TwinSource.expert_id == expert_id,
            TwinSource.status == "review",
            TwinLearned.status == "pending",
        )
    )).scalar_one()
    changed = len(await testset.pending(session, expert_id))
    return int(questions) + int(sources) + changed


async def items(session: AsyncSession, expert_id: uuid.UUID, limit: int = 3) -> tuple[int, list[ToTeachItem]]:
    """The count and up to `limit` rows, questions first, then sources, then changed answers."""
    total = await count(session, expert_id)
    found = await _question_items(session, expert_id, limit)
    if len(found) < limit:
        for source, pending_points in await _source_rows(session, expert_id, limit - len(found)):
            found.append(ToTeachItem(
                id=str(source.id), kind="source", source_id=str(source.id),
                source_title=source.title or "A source", pending_points=int(pending_points),
            ))
    if len(found) < limit:
        found.extend(await _changed_items(session, expert_id, limit - len(found)))
    return total, found
