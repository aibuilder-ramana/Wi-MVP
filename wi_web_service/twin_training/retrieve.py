"""Search the expert's own teaching: source chunks and similar examples.

Every query filters by expert_id (a twin never sees another expert's
knowledge). The query is embedded in mock mode with a deterministic local
vector and in live mode through llm_gateway; a dimension other than 1536 (the
gateway's 384-dim offline fallback) means "no search", not an error.
"""
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import TwinChunk, TwinExample, TwinSource

from . import llm

logger = logging.getLogger("wi_web_service.twin_training.retrieve")


@dataclass(frozen=True)
class ChunkHit:
    source_id: uuid.UUID
    title: str | None
    role: str
    text: str
    position: int
    distance: float


@dataclass(frozen=True)
class ExampleHit:
    kind: str
    question: str
    answer: str
    explanation: str | None
    distance: float


@dataclass(frozen=True)
class Retrieval:
    embedding_ok: bool
    chunks: tuple[ChunkHit, ...]
    examples: tuple[ExampleHit, ...]


async def search(session: AsyncSession, expert_id: uuid.UUID, query: str, *, user_id: uuid.UUID,  # noqa: PLR0913
                 chunk_limit: int = 6, example_limit: int = 4) -> Retrieval:
    """The closest source chunks (active sources only) and examples of this expert."""
    try:
        vector = await llm.embed(query, user_id)
    except Exception as error:  # noqa: BLE001 - a failed embedding means no retrieval, not a failed reply
        logger.warning("twin training: embedding failed",
                       extra={"expert_id": str(expert_id), "error": type(error).__name__})
        return Retrieval(False, (), ())
    if len(vector) != llm.EMBEDDING_DIM:
        logger.warning("twin training: embedding has the wrong dimension, no search",
                       extra={"expert_id": str(expert_id), "dimension": len(vector)})
        return Retrieval(False, (), ())

    chunk_distance = TwinChunk.embedding.cosine_distance(vector)
    chunk_rows = (await session.execute(
        select(TwinSource.id, TwinSource.title, TwinSource.role, TwinChunk.text, TwinChunk.position,
               chunk_distance.label("distance"))
        .join(TwinChunk, TwinChunk.source_id == TwinSource.id)
        .where(TwinChunk.expert_id == expert_id, TwinSource.status == "active")
        .order_by(chunk_distance)
        .limit(chunk_limit)
    )).all()

    priority = case((TwinExample.kind == "corrected", 0), (TwinExample.kind == "approved", 1), else_=2)
    example_distance = TwinExample.embedding.cosine_distance(vector)
    example_rows = (await session.execute(
        select(TwinExample.kind, TwinExample.question, TwinExample.answer, TwinExample.explanation,
               example_distance.label("distance"))
        .where(TwinExample.expert_id == expert_id, TwinExample.embedding.is_not(None))
        .order_by(priority, example_distance)
        .limit(example_limit)
    )).all()

    return Retrieval(
        True,
        tuple(ChunkHit(source_id, title, role, text, position, float(distance))
              for source_id, title, role, text, position, distance in chunk_rows),
        tuple(ExampleHit(kind, question, answer, explanation, float(distance))
              for kind, question, answer, explanation, distance in example_rows),
    )
