"""Gmail content retention: email is a short-lived buffer, never an archive.

Every ingested email's content is kept only long enough for the consumers
(wi_rag, wi_nudges, wi_personfinder) to read it -
INGESTION_GMAIL_CONTENT_TTL_HOURS, 24 by default, counted from when it was
ingested. This sweep then, for each expired Gmail IngestionDocument:

1. deletes its cleaned text (and any legacy raw copy) from cold storage;
2. strips its doc_metadata down to ids, dropping sender, recipients,
   subject and labels, and stamps content_purged_at.

The row itself stays: its source_id is what stops the same message being
fetched and ingested again (persistence.get_recorded_gmail_message_ids),
and graphiti_episode_uuid / content_hash keep the consumers idempotent.
The graph's copy of the text is purged by wi_rag.retention, which owns
the graph - this package never touches it.

A consumer that falls more than the TTL behind finds the content gone and
skips that email; that is the intended trade.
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

logger = logging.getLogger("wi_connectors.core.retention")

# The only doc_metadata keys a purged Gmail document keeps: opaque ids and
# the receive time, none of them content.
KEPT_METADATA_KEYS = ("connector_type", "connection_id", "message_id", "thread_id", "internal_date")
BATCH_SIZE = 200


def purged_metadata(metadata: Optional[dict], now: datetime) -> dict:
    kept = {key: value for key, value in (metadata or {}).items() if key in KEPT_METADATA_KEYS}
    kept["content_purged_at"] = now.isoformat()
    return kept


async def purge_expired_gmail_content(now: Optional[datetime] = None) -> int:
    """One pass over every expired, not yet purged Gmail document. Returns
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
                    IngestionDocument.doc_metadata["content_purged_at"].as_string().is_(None),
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
