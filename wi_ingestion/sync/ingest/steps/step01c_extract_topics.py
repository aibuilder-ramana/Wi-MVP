"""Best-effort topic/category extraction, written straight to the
topic_links table - see wi_ingestion/topics/extractor.py's module
docstring for why this exists as a separate, code-controlled ledger
rather than relying on Graphiti's graph extraction for topic coverage.

Runs after ProcessRawItem (uses ctx.processed's already-normalized
content, which is uniform across connector types) for BOTH gmail and
calendar - unlike the financial-transaction step, topics apply to
calendar items just as much as emails. Never sets ctx.result - a miss or
DB hiccup here must never short-circuit or fail the real ingestion
pipeline; the graph write is still what matters for free-text answers,
this table is additive, specifically for exact aggregation.
"""
import logging
from datetime import datetime, timezone

from sqlalchemy.dialects.postgresql import insert as pg_insert

from wi_data_access.models import TopicLink
from wi_data_access.pipeline import Step
from wi_data_access.utils.database import db_manager

from ....topics.extractor import extract_topics
from ..context import IngestionContext

logger = logging.getLogger("wi_ingestion")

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

            async with db_manager.session() as session:
                for extracted in topics:
                    stmt = pg_insert(TopicLink).values(
                        user_id=ctx.user_id,
                        connection_id=ctx.connection_id,
                        raw_item_id=raw_item_id,
                        connector_type=ctx.connector_type,
                        topic=extracted.topic,
                        category=extracted.category,
                        occurred_at=occurred_at,
                    ).on_conflict_do_nothing(
                        index_elements=["connection_id", "raw_item_id", "topic"],
                    )
                    await session.execute(stmt)
        except Exception:
            logger.exception(
                "ExtractTopics failed for item %s",
                (ctx.processed or {}).get("source_id"),
            )
