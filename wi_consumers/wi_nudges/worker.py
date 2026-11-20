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
import contextlib
import logging
import os
import signal
import socket
import time

from llm_gateway.observability import init_error_tracking
from wi_common.config import get_settings
from wi_common.db.schema_guard import ensure_code_matches_database
from wi_common.db.session import db_manager
from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig

from . import delivery, ingestion_consumer, scheduling
from .config import get_config
from .deadlines import llm as deadline_llm
from .deadlines import sender as deadline_sender

logger = logging.getLogger("wi_nudges.worker")
_HEARTBEAT_SECONDS = 60
_PURGE_SECONDS = 6 * 3600
_CONFIG_ALARM_SECONDS = 600


async def run_forever(sender: delivery.Sender, stop: asyncio.Event, worker_id: str) -> None:
    """Polls for due reminders every poll_interval_seconds - or, when Cloud
    Tasks is configured (each reminder fires from its own task), only
    sweeps every sweep_interval_seconds for any a task missed, leaving the
    last sweep_grace_seconds to their tasks."""
    cfg = get_config()
    sweeping = cfg.cloud_tasks_enabled
    last_heartbeat = float("-inf")      # not 0.0: time.monotonic() can be small on a freshly booted host
    last_sweep = float("-inf")
    totals = delivery.RunStats()
    while not stop.is_set():
        stats = None
        try:
            if not sweeping:
                stats = await delivery.run_once(sender, worker_id)
            elif time.monotonic() - last_sweep >= cfg.sweep_interval_seconds:
                stats = await delivery.run_once(sender, worker_id, grace_seconds=cfg.sweep_grace_seconds)
                # A full batch means more is overdue: sweep again on the next pass.
                last_sweep = time.monotonic() if stats.claimed < cfg.claim_batch_size else float("-inf")
            else:
                stats = delivery.RunStats()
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
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=cfg.poll_interval_seconds)


async def run_deadlines_forever(sender: deadline_sender.Sender, stop: asyncio.Event, worker_id: str) -> None:
    """Asks about deadlines found in email, and sweeps. Its own loop so a slow
    or failing suggestion never delays a due reminder. Does nothing visible
    until nudges_deadlines_send_enabled is on (shadow mode)."""
    cfg = get_config()
    last_purge = last_alarm = float("-inf")      # not 0.0: time.monotonic() can be small on a freshly booted host
    while not stop.is_set():
        try:
            flags = get_settings().feature_flags
            if (flags.nudges_deadlines_enabled or flags.nudges_commitments_enabled) and flags.nudges_ingestion_consumer_enabled and (
                time.monotonic() - last_alarm >= _CONFIG_ALARM_SECONDS
            ):
                problem = deadline_llm.config_problem()
                if problem:
                    logger.critical("deadline extraction cannot run: %s", problem)
                last_alarm = time.monotonic()
            stats = await deadline_sender.run_once(sender, worker_id)
            if stats.sent or stats.failed or stats.unknown or stats.retried or stats.expired:
                logger.info(
                    "deadline suggestions sent=%d retried=%d failed=%d unknown=%d expired=%d held=%d",
                    stats.sent, stats.retried, stats.failed, stats.unknown, stats.expired, stats.held,
                    extra={"worker_id": worker_id},
                )
            if flags.nudges_plumbing_enabled and time.monotonic() - last_purge >= _PURGE_SECONDS:
                purged = await deadline_sender.purge()
                if purged:
                    logger.info("purged %d old deadline suggestions", purged)
                last_purge = time.monotonic()
        except Exception:
            logger.error("deadline suggestions pass failed", exc_info=True)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=cfg.poll_interval_seconds)


async def main() -> None:
    # Shared JSON logging, with emails and phone numbers masked (wi_common.utils.pii).
    from wi_common.utils.logging import configure_logging
    configure_logging("wi-nudges-worker", level=getattr(logging, os.environ.get("LOG_LEVEL", "INFO").upper(), logging.INFO))
    init_error_tracking("wi-nudges-worker")  # Sentry - off until SENTRY_DSN is set
    from wi_common.telemetry import init_telemetry, shutdown_telemetry
    init_telemetry("wi-nudges-worker")  # OpenTelemetry - export off until OTEL_EXPORTER_OTLP_ENDPOINT is set
    scheduling.install()  # Cloud Tasks for every fire time this worker sets (no-op until configured)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    worker_id = f"{socket.gethostname()}-{os.getpid()}"
    logger.info("nudges worker starting", extra={"worker_id": worker_id})
    await ensure_code_matches_database("wi-nudges-worker")
    if get_config().cloud_tasks_enabled:
        try:
            await scheduling.backfill()   # tasks for reminders scheduled before this start
        except Exception:
            logger.error("cloud tasks backfill failed; the sweep still sends every due reminder", exc_info=True)
    try:
        sender = MetaWhatsAppClient(MetaWhatsAppConfig())
        await asyncio.gather(
            run_forever(sender, stop, worker_id),
            run_deadlines_forever(sender, stop, worker_id),
            # Same process, same service, no new infrastructure - a
            # feature-flagged no-op (ingestion_consumer.run) until turned
            # on; see wi_common.config.FeatureFlags.nudges_ingestion_consumer_enabled.
            ingestion_consumer.run(stop),
        )
    finally:
        await db_manager.close()
        logger.info("nudges worker stopped", extra={"worker_id": worker_id})
        await scheduling.drain()
        shutdown_telemetry()


if __name__ == "__main__":
    asyncio.run(main())
