"""Cleanup of Gmail content stored before content moved into the event.

New emails are never stored: the cleaned text and the sender/recipients/
subject travel only inside the ingestion event on Kafka (see
wi_connectors.core.steps), and the IngestionDocument row keeps ids only.

Documents recorded before that change still have their text in cold
storage and their sender/subject in doc_metadata. Once they are older than
INGESTION_GMAIL_CONTENT_TTL_HOURS (so no consumer can still be reading
them), this sweep:

1. deletes the text (and any legacy raw copy) from cold storage;
2. strips doc_metadata to ids, and clears content_location.

The row itself stays: its source_id is what stops the same message being
fetched and ingested again (persistence.get_recorded_gmail_message_ids).
The graph's copy of the text is purged by wi_rag.retention.
When no stored content is left, every pass is a single empty query.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select

from wi_common.config import get_settings
from wi_common.db.models import IngestionDocument, SourceType
from wi_common.db.session import db_manager
from wi_common.storage import get_cold_storage
from wi_connectors.core.steps import stored_metadata

logger = logging.getLogger("wi_connectors.core.retention")

BATCH_SIZE = 200


def purged_metadata(metadata: Optional[dict], now: datetime) -> dict:
    kept = stored_metadata(metadata or {})
    kept["content_purged_at"] = now.isoformat()
    return kept


async def purge_expired_gmail_content(now: Optional[datetime] = None) -> int:
    """One pass over every expired Gmail document that still has stored
    content. Returns
    how many were purged. A document whose storage delete fails is left as
    it is and retried on the next pass."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=get_settings().ingestion.gmail_content_ttl_hours)
    storage = get_cold_storage()
    purged = 0
    while True:
        async with db_manager.session() as session:
            documents = (await session.execute(
                select(IngestionDocument)
                .where(
                    IngestionDocument.source_type == SourceType.GMAIL_MESSAGE,
                    IngestionDocument.created_at < cutoff,
                    IngestionDocument.content_location.is_not(None),
                    IngestionDocument.content_location != "",
                )
                .order_by(IngestionDocument.created_at)
                .limit(BATCH_SIZE)
                .with_for_update(skip_locked=True)
            )).scalars().all()
            if not documents:
                return purged
            done = 0
            for document in documents:
                try:
                    await storage.delete_document_objects(document.id, document.content_location)
                except Exception:
                    logger.exception("gmail retention: could not delete content for document=%s", document.id)
                    continue
                document.doc_metadata = purged_metadata(document.doc_metadata, now)
                document.content_location = None
                done += 1
        purged += done
        if done == 0:
            return purged               # every delete in this batch failed; try again next pass


async def run(stop: Optional[asyncio.Event] = None) -> None:
    """Sweeps on startup, then every INGESTION_RETENTION_SWEEP_INTERVAL_SECONDS."""
    stop = stop or asyncio.Event()
    interval = get_settings().ingestion.retention_sweep_interval_seconds
    while not stop.is_set():
        try:
            purged = await purge_expired_gmail_content()
            if purged:
                logger.info("gmail retention: purged content of %d documents", purged)
        except Exception:
            logger.exception("gmail retention sweep failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass
