"""Background reading of a twin source (X07b): fetch, extract, points, chunks.

A source is created as `reading`; this task does the slow work outside any
request transaction, then saves the learned points and embedded chunks and
moves it to `review`. A crash or a restart leaves it `reading`; the read API
marks it `failed` (`interrupted`) after 10 minutes and the expert can retry.
Never log the source text or its full URL.
"""
import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from llm_gateway.credits import charged_to
from llm_gateway.usage import Feature
from wi_common import credits
from wi_common.db.models import Expert, TwinChunk, TwinLearned, TwinSource
from wi_common.db.session import db_manager
from wi_expert.config import get_settings
from wi_expert.expert_chats import events

from . import extract, fetch, llm, youtube

logger = logging.getLogger("wi_expert.twin_training.processing")

STALE_AFTER = timedelta(minutes=10)
MAX_TEXT_CHARS = extract.MAX_TEXT_CHARS
TASKS: set[asyncio.Task[None]] = set()


class SourceEvent(BaseModel):
    source_id: str
    status: str


def spawn(source_id: uuid.UUID, *, text: str | None = None, title: str | None = None) -> None:
    task = asyncio.create_task(process(source_id, text=text, title=title))
    TASKS.add(task)

    def done(finished: asyncio.Task[None]) -> None:
        TASKS.discard(finished)
        if finished.cancelled():
            return
        try:
            finished.result()
        except Exception:  # noqa: BLE001 - the source already says failed; the type only, never the content
            logger.exception("twin training: source task failed", extra={"source_id": str(source_id)})

    task.add_done_callback(done)


async def _fail(source_id: uuid.UUID, code: str) -> None:
    async with db_manager.session() as session:
        source = await session.get(TwinSource, source_id, with_for_update=True)
        if source is None or source.status == "removed":
            return
        source.status, source.error = "failed", code
        expert = await session.get(Expert, source.expert_id)
        user_id = expert.user_id if expert is not None else None
    if user_id is not None:
        await events.safely("twin source failed",
                            events.publish([user_id], "twin_source",
                                           SourceEvent(source_id=str(source_id), status="failed")),
                            source_id=str(source_id))


def _code(error: Exception) -> str:
    if isinstance(error, (extract.NoText, youtube.NoTranscript)):
        return "no_text"
    if isinstance(error, fetch.UnsafeURL):
        return "unsafe_url"
    if isinstance(error, fetch.FetchError):
        return error.code
    return "processing"


async def _read(source: TwinSource, *, text: str | None, title: str | None) -> tuple[str, str, str]:
    """(title, text, kind) outside any database transaction."""
    if text is not None:
        source_text = text[:MAX_TEXT_CHARS]
        return (title or "File", source_text, source.kind)
    if source.kind == "video":
        if not source.url:
            raise extract.NoText
        video_title, transcript = await youtube.transcript(source.url)
        return video_title, transcript, source.kind
    if not source.url:
        raise extract.NoText
    pages = await fetch.crawl(source.url)
    title_from_page = ""
    texts: list[str] = []
    for page in pages:
        if page.content_type.split(";")[0] not in fetch.HTML_TYPES:
            continue
        page_title, page_text = extract.html_page(page.body)
        title_from_page = title_from_page or page_title
        texts.append(page_text)
    if not texts:
        raise extract.NoText
    return title_from_page or (title or "Web page"), "\n\n".join(texts)[:MAX_TEXT_CHARS], source.kind


async def process(source_id: uuid.UUID, *, text: str | None = None, title: str | None = None) -> None:
    request = None
    try:
        async with db_manager.session() as session:
            source = await session.get(TwinSource, source_id)
            if source is None or source.status == "removed":
                return
            kind, url = source.kind, source.url
            source_snapshot = TwinSource(
                id=source.id, expert_id=source.expert_id, kind=kind, role=source.role, url=url,
                title=source.title, status=source.status,
            )
            expert = await session.get(Expert, source.expert_id)
            if expert is None:
                return
            expert_user_id = expert.user_id
        request = await credits.start(expert_user_id, "expert")
        with charged_to(request):
            page_title, source_text, _ = await _read(source_snapshot, text=text, title=title)
            points = await extract.points(source_text, expert_user_id=expert_user_id,
                                          live=get_settings().app.expert_twin_live(),
                                          feature=Feature.EXPERT_TWIN_SOURCES)
            chunks = extract.chunks(source_text)
            vectors = await llm.embed_many(chunks, expert_user_id, feature=Feature.EXPERT_TWIN_SOURCES)
        credits.check_refusal(request)
        embedded: list[tuple[int, str, list[float]]] = []
        for position, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
            # A failed batch leaves None for its positions; the other chunks and
            # the points are still saved.
            if vector is not None and len(vector) == llm.EMBEDDING_DIM:
                embedded.append((position, chunk, vector))

        async with db_manager.session() as session:
            source = await session.get(TwinSource, source_id, with_for_update=True)
            if source is None or source.status == "removed":
                return
            await session.execute(delete(TwinLearned).where(TwinLearned.source_id == source_id))
            await session.execute(delete(TwinChunk).where(TwinChunk.source_id == source_id))
            for position, point in enumerate(points):
                session.add(TwinLearned(source_id=source_id, text=point[:400], status="pending", position=position))
            for position, chunk, vector in embedded:
                session.add(TwinChunk(source_id=source_id, expert_id=source.expert_id, text=chunk,
                                      embedding=vector, position=position))
            source.title = (page_title or source.title or "Source")[:500]
            source.status, source.error = "review", None
            source.fetched_at = datetime.now(UTC)
            source.content_hash = extract.content_hash(source_text)
            if request and (points or embedded):
                await credits.save_charge(session, request)
        await events.safely("twin source ready",
                            events.publish([expert_user_id], "twin_source",
                                           SourceEvent(source_id=str(source_id), status="review")),
                            source_id=str(source_id))
    except Exception as error:  # noqa: BLE001 - the API wants a stable error code, never the content
        code = request.refusal if request and request.refusal else _code(error)
        logger.warning("twin training: source failed",
                       extra={"source_id": str(source_id), "code": code, "error": type(error).__name__})
        await _fail(source_id, code)


async def mark_stale(session: AsyncSession, expert_id: uuid.UUID) -> None:
    """A source left reading after a restart becomes failed, retryable."""
    cutoff = datetime.now(UTC) - STALE_AFTER
    rows = (await session.execute(
        select(TwinSource).where(TwinSource.expert_id == expert_id, TwinSource.status == "reading",
                                 TwinSource.updated_at < cutoff)
    )).scalars()
    for source in rows:
        source.status, source.error = "failed", "interrupted"
