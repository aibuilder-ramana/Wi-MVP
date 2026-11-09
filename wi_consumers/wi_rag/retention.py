"""The graph half of Gmail content retention (the other half, cold storage
and the IngestionDocument row, is wi_connectors.core.retention).

Every Gmail episode keeps the email's text and subject only for
INGESTION_GMAIL_CONTENT_TTL_HOURS after it was graphed; this sweep then
blanks them (GraphService.purge_gmail_episode_content). The facts and
entities Graphiti extracted stay - they are what answers are built from.

Runs inside wi_super_root's process next to the ingestion consumer, which
already holds the GraphService.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from wi_common.config import get_settings
from wi_rag.graph import get_graph_service

logger = logging.getLogger("wi_rag.retention")


async def purge_expired_gmail_episodes(now: Optional[datetime] = None) -> int:
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=get_settings().ingestion.gmail_content_ttl_hours)
    return await get_graph_service().purge_gmail_episode_content(cutoff)


async def run(stop: Optional[asyncio.Event] = None) -> None:
    """Sweeps on startup, then every INGESTION_RETENTION_SWEEP_INTERVAL_SECONDS."""
    stop = stop or asyncio.Event()
    interval = get_settings().ingestion.retention_sweep_interval_seconds
    while not stop.is_set():
        try:
            purged = await purge_expired_gmail_episodes()
            if purged:
                logger.info("gmail retention: purged content of %d graph episodes", purged)
        except Exception:
            logger.exception("graph retention sweep failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass
