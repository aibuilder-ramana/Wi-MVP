"""Every step of the per-item ingest pipeline (see wi_data_access.pipeline
for the Step interface each implements), combined into one file - there's
no benefit to one file per step when each step is this small; splitting
them only added files to navigate. INGEST_PIPELINE at the bottom is the
order they run in - reorder, add, or remove a step by editing that list;
nothing else needs to change.
"""
import logging
import uuid
from datetime import datetime, timezone

from wi_data_access.event_log import emit_event
from wi_data_access.pipeline import Step
from wi_data_access.storage import get_cold_storage
from wi_data_access.utils.database import db_manager

from .. import persistence
from ..connectors.base import ConnectorRegistry
from ..topics import extract_topics
from ..utils import hash_content
from .context import IngestionContext

logger = logging.getLogger("wi_producer")


class ProcessRawItem(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        processor = ConnectorRegistry.get_processor(ctx.connector_type)
        if processor is None:
            raise NotImplementedError(f"{ctx.connector_type} processing is not implemented yet")
        ctx.processed = await processor.process(ctx.raw_item)
        ctx.content = ctx.processed.get("content", "")
        ctx.content_hash = hash_content(ctx.content)


# Best-effort topic/category extraction, written straight to the
# topic_links table - see wi_producer/topics.py's module docstring for
# why this exists as a separate, code-controlled ledger rather than
# relying on Graphiti's graph extraction for topic coverage.
#
# Runs after ProcessRawItem (uses ctx.processed's already-normalized
# content, which is uniform across connector types) for BOTH gmail and
# calendar - unlike a financial-transaction step, topics apply to
# calendar items just as much as emails. Never sets ctx.result - a miss or
# DB hiccup here must never short-circuit or fail the real ingestion
# pipeline; the graph write is still what matters for free-text answers,
# this table is additive, specifically for exact aggregation.
_OCCURRED_AT_KEY = {"gmail": "internal_date", "calendar": "start_time"}


def _parse_occurred_at(ctx: IngestionContext) -> datetime:
    key = _OCCURRED_AT_KEY.get(ctx.connector_type)
    raw = (ctx.processed.get("metadata") or {}).get(key) if key else None
    if raw:
        try:
            dt = datetime.fromisoformat(raw)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return ctx.reference_time or datetime.now(timezone.utc)


class ExtractTopics(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        if ctx.connector_type not in ("gmail", "calendar") or not ctx.processed:
            return
        try:
            content = ctx.processed.get("content") or ""
            if not content.strip():
                return
            topics = await extract_topics(ctx.user_id, content)
            if not topics:
                return

            raw_item_id = str(ctx.processed.get("source_id"))
            occurred_at = _parse_occurred_at(ctx)

            await persistence.record_topic_links(
                ctx.user_id, ctx.connection_id, ctx.connector_type, raw_item_id, occurred_at,
                [(extracted.topic, extracted.category) for extracted in topics],
            )
        except Exception:
            logger.exception(
                "ExtractTopics failed for item %s",
                (ctx.processed or {}).get("source_id"),
            )


class PersistSourceRow(Step[IngestionContext]):
    """No source-row write any more (gmail_messages/gmail_threads/
    calendar_events were dropped 2026-10-31 - see persistence.py's module
    docstring) - persist_fn now just derives this item's identity
    (source_id, reference_time) with no DB round trip, and this step's
    only real job is deciding whether this exact content has already
    been fully graphed. Setting ctx.result here is what lets
    already-graphed content skip every step after this one.
    """

    async def run(self, ctx: IngestionContext) -> None:
        persist_fn = ConnectorRegistry.get_persist_fn(ctx.connector_type)
        if persist_fn is None:
            raise NotImplementedError(f"{ctx.connector_type} processing is not implemented yet")

        source_id, reference_time = await persist_fn(ctx.connection_id, ctx.raw_item)
        ctx.source_row_id = source_id
        ctx.reference_time = reference_time

        async with db_manager.session() as session:
            existing = await persistence.get_ingestion_document(
                session, ctx.connector_type, ctx.source_row_id
            )
            ctx.is_new = existing is None
            # Must read this before RecordIngestionDocument's
            # upsert_ingestion_document overwrites doc_metadata below -
            # detect_reschedule needs the *previous* start_time, which
            # only exists on `existing` right up until that write happens.
            ctx.rescheduled_from = persistence.detect_reschedule(
                ctx.connector_type, existing, reference_time
            )
            already_graphed = (
                existing is not None
                and existing.content_hash == ctx.content_hash
                and existing.graphiti_episode_uuid is not None
            )
            if already_graphed:
                ctx.result = {
                    "status": "unchanged",
                    "is_new": ctx.is_new,
                    "document_id": str(existing.id),
                    "graphiti_episode_uuid": existing.graphiti_episode_uuid,
                    # Same title/source_id fields BuildIngestedResult sets
                    # for the normal path - see its comment for why.
                    # Without these here too, every already-graphed item
                    # (the common case on a repeat sync) showed up in the
                    # dashboard's item-level view with no title at all.
                    "title": (ctx.processed or {}).get("title"),
                    "source_id": (ctx.processed or {}).get("source_id"),
                }
                return
            ctx.doc_id = existing.id if existing is not None else uuid.uuid4()


class UploadToColdStorage(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        ctx.content_location = await get_cold_storage().put_ingestion_document_content(
            ctx.doc_id, ctx.content
        )
        # Best-effort, additive durability layer - a connector's raw
        # payload (e.g. Gmail's full API message response) wasn't kept
        # anywhere before this, so no assertion could point back to an
        # exact original message, only the derived/cleaned text. Never
        # lets a raw-storage failure (or a connector that provides no raw
        # payload at all) affect ingestion itself - content_location above
        # is what actually feeds the graph and is already durable by the
        # time this runs.
        raw_payload = ctx.raw_item.get("raw_payload") if isinstance(ctx.raw_item, dict) else None
        if raw_payload is not None:
            try:
                raw_location = await get_cold_storage().put_raw_message(ctx.doc_id, raw_payload)
                if ctx.processed is not None:
                    ctx.processed.setdefault("metadata", {})["raw_content_location"] = raw_location
            except Exception:
                logger.exception("failed to upload raw message to cold storage, continuing without it")


class RecordIngestionDocument(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        async with db_manager.session() as session:
            document = await persistence.upsert_ingestion_document(
                session, ctx.user_id, ctx.connector_type, ctx.source_row_id, ctx.doc_id,
                ctx.content_hash, ctx.content_location, ctx.processed.get("metadata"),
            )
            ctx.document_id = document.id
            # This step only runs for genuinely new-or-changed content -
            # PersistSourceRow above already short-circuits the
            # already-graphed/unchanged case before reaching here - so
            # every document written here is exactly one real event for
            # every consumer (wi_nudges, wi_personfinder, wi_rag, ...) to
            # pick up independently. Same transaction as the document
            # write: either both commit or neither does.
            await emit_event(
                session,
                user_id=ctx.user_id,
                source_type=document.source_type,
                source_id=document.source_id,
                content_location=document.content_location,
                content_hash=document.content_hash,
            )
            await persistence.update_earliest_reference_time(
                session, ctx.connection_id, ctx.connector_type, ctx.reference_time,
            )


class PushToGraph(Step[IngestionContext]):
    """The actual graph write - Graphiti's LLM extraction + embedding, the
    multi-second-to-tens-of-seconds (or much longer, relayed) part this
    whole step split exists to keep out of a held-open Postgres
    transaction.
    """

    async def run(self, ctx: IngestionContext) -> None:
        episode_result = await ctx.graph_service.add_episode(
            user_id=ctx.user_id,
            name=ctx.processed.get("title", "Untitled"),
            episode_body=ctx.content,
            source_description=f"{ctx.connector_type} via Wi ingestion",
            reference_time=ctx.reference_time,
            connector_type=ctx.connector_type,
        )
        ctx.episode_uuid = str(episode_result.episode.uuid)


class WriteSupersedesEdge(Step[IngestionContext]):
    """When a calendar event's start_time genuinely changed on this sync
    (see persistence.persist_calendar_event's _rescheduled_from), asks
    GraphService to write a real (new episode)-[:SUPERSEDES]->(old
    episode) edge - the design doc's "invalidate/link SUPERSEDES, don't
    delete" bi-temporal pattern, as real graph structure instead of only
    ever being reconstructed at query time. All the actual graph work
    (finding the old episode, writing the edge) lives in
    GraphService.write_supersedes_edge - this step just resolves the
    inputs from ctx and decides how to react to the outcome.

    Deliberately additive, not a replacement: wi_super_root/query/
    structured/events.py's compute_event_history_result still works the
    same way it does today (re-deriving history by scanning raw episode
    content) and is untouched by this - it's already verified correct.
    Best-effort by design: on any failure, logs and moves on - never
    blocks or fails ingestion over this.
    """

    async def run(self, ctx: IngestionContext) -> None:
        if ctx.connector_type != "calendar" or not ctx.rescheduled_from or not ctx.episode_uuid:
            return
        try:
            title = (ctx.processed or {}).get("title")
            if not title:
                return
            found = await ctx.graph_service.write_supersedes_edge(
                ctx.user_id, ctx.episode_uuid, title, ctx.rescheduled_from.isoformat(),
            )
            if not found:
                logger.warning(
                    "WriteSupersedesEdge: no prior episode found matching the previous start "
                    "time for %r - skipping (compute_event_history_result is unaffected)", title,
                )
        except Exception:
            logger.exception("WriteSupersedesEdge failed, continuing without it")


class WriteAttendsEdges(Step[IngestionContext]):
    """Deterministically ensures every real calendar attendee has a
    correctly-attributed ATTENDS edge to this episode's Event node - the
    same "deterministic fact over incomplete LLM extraction" pattern
    already used for the "Name <email>" binding fix in
    processors/calendar.py and for WriteSupersedesEdge above. All the
    actual graph work lives in GraphService.write_attends_edges - this
    step just resolves ctx.raw_item's attendee list and decides how to
    react to failure.

    Found live (2026-10, complex-query testing): when a calendar event
    has MULTIPLE attendees, Graphiti's own edge extraction can
    misattribute one attendee's ATTENDS fact onto a DIFFERENT attendee's
    Person node - confirmed directly in the graph: a real "Priya Deshmukh
    is attending..." fact ended up as an edge sourced from Victor Hale's
    node, while Priya's own node had zero ATTENDS edges at all. This
    polluted Victor Hale's retrieved context with a fact that wasn't
    about him, and left Priya's own attendance undiscoverable under her
    own name entirely. We already know the correct, complete attendee
    list for every calendar event (CalendarEvent.attendees, passed
    straight through via ctx.raw_item) - no LLM guessing needed. Best-
    effort: any failure logs and moves on, never blocks ingestion.
    """

    async def run(self, ctx: IngestionContext) -> None:
        if ctx.connector_type != "calendar" or not ctx.episode_uuid:
            return
        attendees = (ctx.raw_item or {}).get("attendees") or []
        if not attendees:
            return
        try:
            await ctx.graph_service.write_attends_edges(ctx.user_id, ctx.episode_uuid, attendees)
        except Exception:
            logger.exception("WriteAttendsEdges failed, continuing without it")


class MarkGraphSynced(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        async with db_manager.session() as session:
            await persistence.mark_graphiti_episode_synced(session, ctx.document_id, ctx.episode_uuid)


class BuildIngestedResult(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        ctx.result = {
            "status": "ingested",
            "is_new": ctx.is_new,
            "document_id": str(ctx.document_id),
            "graphiti_episode_uuid": ctx.episode_uuid,
            # title/source_id: every processor (see processors/gmail.py,
            # processors/calendar.py) sets these generically regardless of
            # connector type - carried into the result so sync/runner.py's
            # per-item IngestionItemEvent logging has something readable to
            # show ("Email: ...", "Calendar Event: ...") without needing to
            # know each connector's raw item shape itself.
            "title": (ctx.processed or {}).get("title"),
            "source_id": (ctx.processed or {}).get("source_id"),
        }


INGEST_PIPELINE: list[Step[IngestionContext]] = [
    ProcessRawItem(),
    # ExtractTopics() re-enabled 2026-09-30: category_count_* golden
    # questions (0/11 pass) confirmed the free-text path structurally
    # cannot answer "how many people emailed about category X" - a
    # category is a property on a Topic node, not searchable text, so no
    # keyword search finds it. Re-enabled alongside
    # ClassifyStructuredIntent()/RunStructuredQuery() in
    # wi_super_root/query/steps/__init__.py, which reads TopicLink.
    ExtractTopics(),
    PersistSourceRow(),
    UploadToColdStorage(),
    RecordIngestionDocument(),
    PushToGraph(),
    WriteSupersedesEdge(),
    WriteAttendsEdges(),
    MarkGraphSynced(),
    BuildIngestedResult(),  # always last - guarantees ctx.result is never None
]

__all__ = [
    "INGEST_PIPELINE",
    "BuildIngestedResult",
    "ExtractTopics",
    "MarkGraphSynced",
    "PersistSourceRow",
    "ProcessRawItem",
    "PushToGraph",
    "RecordIngestionDocument",
    "UploadToColdStorage",
    "WriteAttendsEdges",
    "WriteSupersedesEdge",
]
