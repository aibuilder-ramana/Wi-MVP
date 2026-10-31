"""The always-on delivery worker - its own Railway service
(`python -m wi_nudges.worker`). Railway Cron's minimum is 5 minutes with
drift, so minute-level reminders need a process that polls continuously.

Every pass: reap abandoned claims, claim due occurrences, send. Every
minute it also repairs recurring series missing their next occurrence and
logs a heartbeat (ids and counts only, never reminder text). SIGTERM
finishes the current pass and exits, so a redeploy never abandons a
half-sent batch.
"""
import asyncio
import logging
import os
import signal
import socket
import time

from wi_data_access.utils.database import db_manager
from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig

from . import delivery
from . import ingestion_consumer
from .config import get_config

logger = logging.getLogger("wi_nudges.worker")
_HEARTBEAT_SECONDS = 60


async def run_forever(sender, stop: asyncio.Event, worker_id: str) -> None:
    cfg = get_config()
    last_heartbeat = 0.0
    totals = delivery.RunStats()
    while not stop.is_set():
        stats = None
        try:
            stats = await delivery.run_once(sender, worker_id)
            await delivery.apply_pending_status_events()
            for field in ("claimed", "sent", "retried", "not_delivered", "reaped"):
                setattr(totals, field, getattr(totals, field) + getattr(stats, field))
            totals.max_lag_seconds = max(totals.max_lag_seconds, stats.max_lag_seconds)
            if time.monotonic() - last_heartbeat >= _HEARTBEAT_SECONDS:
                repaired = await delivery.repair_series()
                logger.info(
                    "nudges worker heartbeat paused=%s claimed=%d sent=%d retried=%d not_delivered=%d reaped=%d "
                    "repaired=%d max_lag_seconds=%.0f",
                    stats.paused, totals.claimed, totals.sent, totals.retried, totals.not_delivered,
                    totals.reaped, repaired, totals.max_lag_seconds,
                    extra={"worker_id": worker_id},
                )
                totals = delivery.RunStats()
                last_heartbeat = time.monotonic()
        except Exception:
            logger.error("nudges worker pass failed", exc_info=True)
        # A full batch means more is probably due: go straight back for the
        # next one instead of sleeping a whole poll interval per 25 sends.
        if stats is not None and not stats.paused and stats.claimed >= cfg.claim_batch_size:
            continue
        try:
            await asyncio.wait_for(stop.wait(), timeout=cfg.poll_interval_seconds)
        except asyncio.TimeoutError:
            pass


async def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    worker_id = f"{socket.gethostname()}-{os.getpid()}"
    logger.info("nudges worker starting", extra={"worker_id": worker_id})
    try:
        await asyncio.gather(
            run_forever(MetaWhatsAppClient(MetaWhatsAppConfig()), stop, worker_id),
            # Same process, same service, no new infrastructure - a
            # feature-flagged no-op (ingestion_consumer.run) until turned
            # on; see wi_data_access.config.FeatureFlags.nudges_ingestion_consumer_enabled.
            ingestion_consumer.run(stop),
        )
    finally:
        await db_manager.close()
        logger.info("nudges worker stopped", extra={"worker_id": worker_id})


if __name__ == "__main__":
    asyncio.run(main())
