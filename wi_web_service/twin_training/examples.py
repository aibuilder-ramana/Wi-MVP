"""Save one TwinExample with the request_key idempotency and best-effort embedding.

A correction must survive a failed model or embedding (D25): the row is written
first, then the embedding is attempted; if it fails, the row stays with NULL and
retrieval ignores it. The same (expert, request_key) returns the existing row.
"""
import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Expert, TwinExample

from . import llm

logger = logging.getLogger("wi_web_service.twin_training.examples")

# The fixed test set keeps the first ten approved or corrected answers (X09/Q2).
TEST_SET_SIZE = 10
TEST_KINDS = ("approved", "corrected")


async def save(session: AsyncSession, expert: Expert, *, kind: str, question: str, answer: str,  # noqa: PLR0913
               origin: str, request_key: str, explanation: str | None = None, stars: int | None = None,
               chat_message_id: uuid.UUID | None = None,
               add_to_test_set: bool = True) -> tuple[TwinExample, bool]:
    """The example, and whether this call created it (False: request_key already saved it)."""
    existing = (await session.execute(
        select(TwinExample).where(TwinExample.expert_id == expert.id, TwinExample.request_key == request_key)
    )).scalar_one_or_none()
    if existing is not None:
        return existing, False

    in_test_set = False
    if add_to_test_set and kind in TEST_KINDS:
        count = await session.scalar(
            select(func.count()).select_from(TwinExample)
            .where(TwinExample.expert_id == expert.id, TwinExample.in_test_set.is_(True))
        )
        in_test_set = int(count or 0) < TEST_SET_SIZE

    example = TwinExample(
        expert_id=expert.id, kind=kind, question=question, answer=answer, explanation=explanation,
        stars=stars, origin=origin, request_key=request_key, chat_message_id=chat_message_id,
        in_test_set=in_test_set,
    )
    session.add(example)
    await session.flush()

    try:
        vector = await llm.embed(question, expert.user_id)
    except Exception as error:  # noqa: BLE001 - the row is already saved; the type only, never the text
        logger.warning("twin training: example embedding failed",
                       extra={"expert_id": str(expert.id), "error": type(error).__name__})
        return example, True
    if len(vector) == llm.EMBEDDING_DIM:
        example.embedding = vector
        await session.flush()
    else:
        logger.warning("twin training: example embedding has the wrong dimension, left NULL",
                       extra={"expert_id": str(expert.id), "dimension": len(vector)})
    return example, True
