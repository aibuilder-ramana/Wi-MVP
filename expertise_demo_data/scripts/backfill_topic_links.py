"""One-off backfill: ExtractTopics (step01c) only fires on NEW syncs going
forward - every email/calendar item ingested before that step existed
needs this run once, against the same original content already archived
in cold storage (see wi_data_access.storage's docstring: IngestionDocument
never holds content itself, only a content_location pointer, precisely so
it can be re-read for exactly this kind of re-processing), to populate the
topic_links ledger so category/topic aggregation queries actually see the
older data too.

Idempotent (same ON CONFLICT DO NOTHING as the real ingestion step) - safe
to re-run, including on top of newer data ExtractTopics already covered.
"""
import asyncio

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from wi_data_access.models import CalendarEvent, GmailMessage, IngestionDocument, SourceType, TopicLink
from wi_data_access.storage import get_cold_storage
from wi_data_access.utils.database import db_manager
from wi_ingestion.topics.extractor import extract_topics

_SOURCE_MODEL = {
    SourceType.GMAIL_MESSAGE.value: (GmailMessage, "google_message_id", "internal_date", "gmail"),
    SourceType.CALENDAR_EVENT.value: (CalendarEvent, "google_event_id", "start_time", "calendar"),
}


async def _pending_documents(source_type: str):
    model, raw_id_col, occurred_col, connector_type = _SOURCE_MODEL[source_type]
    raw_id_attr = getattr(model, raw_id_col)
    occurred_attr = getattr(model, occurred_col)
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(
                IngestionDocument.id,
                IngestionDocument.user_id,
                IngestionDocument.content_location,
                model.connection_id,
                raw_id_attr,
                occurred_attr,
            )
            .join(model, model.id == IngestionDocument.source_id)
            .where(IngestionDocument.source_type == source_type)
        )).all()
    return [
        {
            "doc_id": r[0], "user_id": r[1], "content_location": r[2],
            "connection_id": r[3], "raw_item_id": str(r[4]), "occurred_at": r[5],
            "connector_type": connector_type,
        }
        for r in rows
    ]


async def _backfill_source(source_type: str) -> tuple[int, int, int]:
    docs = await _pending_documents(source_type)
    storage = get_cold_storage()
    inserted = skipped_no_topic = errors = 0

    for doc in docs:
        try:
            content = await storage.get_text(doc["content_location"])
        except Exception as e:
            print(f"  ERROR reading content for doc {doc['doc_id']}: {e}")
            errors += 1
            continue

        topics = await extract_topics(doc["user_id"], content)
        if not topics:
            skipped_no_topic += 1
            continue

        async with db_manager.session() as session:
            for extracted in topics:
                stmt = pg_insert(TopicLink).values(
                    user_id=doc["user_id"],
                    connection_id=doc["connection_id"],
                    raw_item_id=doc["raw_item_id"],
                    connector_type=doc["connector_type"],
                    topic=extracted.topic,
                    category=extracted.category,
                    occurred_at=doc["occurred_at"],
                ).on_conflict_do_nothing(
                    index_elements=["connection_id", "raw_item_id", "topic"],
                )
                await session.execute(stmt)
        print(f"  OK: {doc['raw_item_id']} -> {[(t.topic, t.category) for t in topics]}")
        inserted += 1

    return inserted, skipped_no_topic, errors


async def main():
    for source_type in (SourceType.GMAIL_MESSAGE.value, SourceType.CALENDAR_EVENT.value):
        print(f"\n=== Backfilling {source_type} ===")
        inserted, skipped, errors = await _backfill_source(source_type)
        print(f"{source_type}: {inserted} items with topics inserted, {skipped} with no topic found, {errors} errors.")


if __name__ == "__main__":
    asyncio.run(main())
