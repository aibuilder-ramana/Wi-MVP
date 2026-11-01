"""Runs an incremental sync for every active connection, directly - the one
piece of "scheduling" this service owns.

This does not schedule itself. Something external (Railway Cron, a
Kubernetes CronJob, a cloud scheduler hitting the HTTP endpoint below) is
expected to call run_due_syncs() periodically (e.g. every 3 hours); this
module just answers "what's due right now" and runs it - there is no queue
in between, each connection's sync happens in this same process, one at a
time.

"Due" here means every active connection, every registered connector type
it has scopes for, every time this runs - there is no per-connection
cadence/backoff yet. An incremental sync against an unchanged mailbox is
cheap (Gmail/Calendar return an empty diff for an unchanged historyId/
syncToken), so over-running is not itself a correctness problem, just a
future efficiency one - not needed for the current scale.

Connections are processed concurrently, bounded by SYNC_MAX_CONCURRENT_SYNCS (config.SyncTuningConfig),
rather than one at a time. This workload is I/O-bound - each sync spends
almost all its time waiting on the Google API, Neo4j and the LLM gateway,
not burning CPU - so asyncio concurrency within this one process is the
right tool: it overlaps that waiting across users instead of a Python
thread pool, which would fight the GIL for no benefit here. The semaphore
caps how many connections are in flight at once so a sweep over many users
doesn't slam Google's per-user rate limits or exhaust the Postgres/Neo4j
connection pools. (If this process's single core ever becomes the actual
bottleneck - not the case for an I/O-bound workload - the fix is running
more replica processes of this service, not threads inside one.)

One connection's failure doesn't stop the rest - each gets its own
try/except so a single stuck or erroring account can't block the sweep.
"""
import asyncio
import logging
from typing import Dict, List

from .. import persistence
from .. import push_gmail
from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user
from wi_data_access.models import GoogleConnection
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.logging import configure_logging

from ..config import get_settings
from .connections import connector_types_for_connection
from .pipeline import IngestionPipeline

configure_logging("wi-producer")
logger = logging.getLogger("wi_producer.scheduler")


async def _sync_connection(
    conn: GoogleConnection, connector_types: List[str], semaphore: asyncio.Semaphore
) -> bool:
    """Runs one connection's incremental sync. Returns True on success,
    False if it raised - callers count failures without letting one
    connection's problem propagate and stop the sweep.

    Holds the semaphore for the duration of the sync, so at most
    SYNC_MAX_CONCURRENT_SYNCS (config.SyncTuningConfig) of these are actually running Google/Neo4j/LLM
    calls at once, however many are queued up waiting.
    """
    async with semaphore:
        try:
            pipeline = IngestionPipeline()
            await pipeline.initialize_connectors(conn.user_id, [conn])
            await pipeline.run_incremental_sync(conn.user_id, connector_types=connector_types)
            return True
        except Exception:
            logger.exception(
                "incremental sync failed for connection=%s user=%s", conn.id, conn.user_id
            )
            return False


async def run_due_syncs() -> Dict[str, int]:
    """Run an incremental sync for every (active connection, connector type).

    Runs up to SYNC_MAX_CONCURRENT_SYNCS (config.SyncTuningConfig) connections concurrently (see module
    docstring for why concurrency, not threads). Returns a small summary
    (connections seen, succeeded, failed) - useful both for the CLI's own
    printout and for the HTTP endpoint's response body. Blocks until every
    connection has been attempted.

    A clean no-op while IngestionConfig.auto_sync_enabled is False
    (default, 2026-10-23) - see that config field's own docstring for
    why: this daily sweep is one of the two automatic-sync paths
    disabled while nearly every real production connection's
    REAUTH_REQUIRED flip gets investigated. Manual/on-demand sync
    (POST /sync/trigger) is unaffected by this flag.
    """
    # Gmail watch renewal rides along on whatever cadence this cron
    # already runs at, unconditionally - unlike the sync sweep below, it
    # carries none of the REAUTH_REQUIRED-flip risk auto_sync_enabled
    # exists to contain (see that flag's own docstring), it's just
    # re-registering an idempotent 7-day subscription. Keeps this the
    # only place that needs to run daily instead of standing up a
    # separate Railway Cron service just for this.
    await renew_gmail_watches()

    if not get_data_access_settings().ingestion.auto_sync_enabled:
        logger.info("run_due_syncs: auto_sync_enabled is False, skipping (on-demand sync only)")
        return {"connections_seen": 0, "succeeded": 0, "failed": 0, "skipped": "auto_sync_disabled"}

    connections = await persistence.get_all_active_connections()

    semaphore = asyncio.Semaphore(get_settings().sync.max_concurrent_syncs)
    tasks = []
    connections_seen = 0

    for conn in connections:
        connector_types = connector_types_for_connection(conn)
        if not connector_types:
            continue
        connections_seen += 1
        tasks.append(_sync_connection(conn, connector_types, semaphore))

    results = await asyncio.gather(*tasks) if tasks else []
    succeeded = sum(1 for ok in results if ok)
    failed = len(results) - succeeded

    logger.info(
        "run_due_syncs: %d active connection(s), %d succeeded, %d failed",
        connections_seen, succeeded, failed,
    )
    return {"connections_seen": connections_seen, "succeeded": succeeded, "failed": failed}


async def renew_gmail_watches() -> Dict[str, int]:
    """Re-registers every active gmail-scoped connection's Gmail watch.
    users.watch() maxes out at 7 days and Google's own docs recommend
    renewing daily regardless of how close to expiry a given watch
    actually is - calling it again is just an idempotent extension, so
    this is safe to run on whatever cadence this cron already runs at,
    not only once near-expiry. Sequential, not concurrent like
    _sync_connection - current connection counts don't need it, and a
    failed renewal for one connection (logged, not raised) just leaves
    that connection's existing watch to expire on its own schedule
    rather than blocking everyone else's.
    """
    connections = await persistence.get_all_active_connections()
    renewed = 0
    failed = 0
    for conn in connections:
        if "gmail" not in connector_types_for_connection(conn):
            continue
        try:
            await push_gmail.register_watch(conn.user_id)
            renewed += 1
        except Exception:
            logger.exception(
                "gmail watch renewal failed for connection=%s user=%s", conn.id, conn.user_id,
            )
            failed += 1
    logger.info("renew_gmail_watches: %d renewed, %d failed", renewed, failed)
    return {"renewed": renewed, "failed": failed}


async def rebuild_communities() -> Dict[str, int]:
    """Full Graphiti community rebuild across every user with an active
    connection. Meant to run on its own, less-frequent Railway Cron trigger
    (e.g. nightly) than run_due_syncs - add_episode already passes
    update_communities=True for cheap incremental upkeep between rebuilds,
    but Graphiti's docs note that drifts from optimal grouping over time.

    Same `auto_sync_enabled` gate as run_due_syncs - see its docstring.
    """
    if not get_data_access_settings().ingestion.auto_sync_enabled:
        logger.info("rebuild_communities: auto_sync_enabled is False, skipping")
        return {"communities": 0, "community_edges": 0}

    user_ids = await persistence.get_user_ids_with_active_connection()

    group_ids = [group_id_for_user(user_id) for user_id in user_ids]
    summary = await get_graph_service().build_communities(group_ids=group_ids or None)
    logger.info("rebuild_communities: %d user(s), %s", len(user_ids), summary)
    return summary


async def _main() -> None:
    """Standalone entry point (`python -m wi_producer.sync.scheduler`, e.g.
    from Railway Cron - wi_producer/scheduler.py is a compatibility shim
    that redirects here for a dashboard config not yet updated to this
    path). Unlike the HTTP endpoint, which reuses the already-running API
    process's initialized GraphService, this process is its own
    short-lived script - it has to initialize (and close) the graph
    connection itself.

    `--rebuild-communities` runs the nightly community rebuild instead of
    the default incremental-sync sweep - point a second, separately-timed
    Railway Cron trigger at `python -m wi_producer.sync.scheduler --rebuild-communities`.
    """
    import sys

    graph_service = get_graph_service()
    await graph_service.initialize()
    try:
        if "--rebuild-communities" in sys.argv:
            summary = await rebuild_communities()
        else:
            summary = await run_due_syncs()
        print(summary)
    finally:
        await graph_service.close()
        await db_manager.close()


if __name__ == "__main__":
    asyncio.run(_main())
