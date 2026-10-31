"""Detects when a date-ranged question's requested window isn't fully
ingested yet, so SynthesizeAnswer can say the data is partial instead of
silently answering off whatever's been backfilled so far as if it were
the complete picture. See docs/LANGGRAPH_AGENT_PLAN.md's sibling design
note - this is the "data-completeness-aware answering" piece, scoped
entirely to wi_answer_query.

Deliberately conservative: only fires when there's a real, active sync
that could plausibly close the gap (a RUNNING SyncJob, not stale). A gap
with nothing currently syncing just means "that's genuinely all there
is" - not a "still importing" caveat worth surfacing.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from wi_data_access.models import GoogleConnection, SyncJob
from wi_data_access.pipeline import Step
from wi_data_access.utils.database import db_manager

from ..context import QueryContext

# Same threshold and reasoning as wi_web_service/api/internal.py's own
# "is this user currently syncing" check: a RUNNING row can be stale
# (killed by a redeploy mid-sync, never marked failed) rather than truly
# in progress, so only treat it as active if it started recently.
_STUCK_JOB_THRESHOLD_MINUTES = 30


class CheckDataCompleteness(Step[QueryContext]):
    async def run(self, ctx: QueryContext) -> None:
        if ctx.intent != "PERSONAL_QUESTION" or ctx.since is None:
            return

        async with db_manager.session() as session:
            # Maintained running minimums on GoogleConnection (see
            # wi_producer/persistence.py's update_earliest_reference_time)
            # rather than a live MIN() scan over per-item source rows -
            # there are no such rows any more (gmail_messages/
            # calendar_events were dropped once their content moved to
            # IngestionDocument + cold storage).
            earliest_gmail = (await session.execute(
                select(func.min(GoogleConnection.earliest_gmail_at))
                .where(GoogleConnection.user_id == ctx.user_id)
            )).scalar()
            earliest_calendar = (await session.execute(
                select(func.min(GoogleConnection.earliest_calendar_at))
                .where(GoogleConnection.user_id == ctx.user_id)
            )).scalar()

            earliest_covered = min(
                (d for d in (earliest_gmail, earliest_calendar) if d is not None),
                default=None,
            )
            if earliest_covered is None or earliest_covered <= ctx.since:
                # Fully covered, or no data ingested at all yet (a
                # different problem - NotFoundFallback already handles
                # "nothing found" honestly without this caveat).
                return

            still_syncing = (await session.execute(
                select(SyncJob.id).where(
                    SyncJob.user_id == ctx.user_id,
                    SyncJob.status == "RUNNING",
                    SyncJob.started_at >= datetime.now(timezone.utc) - timedelta(minutes=_STUCK_JOB_THRESHOLD_MINUTES),
                ).limit(1)
            )).scalar()
            if still_syncing is None:
                # Gap exists but nothing is actively closing it right now -
                # not "still importing," just genuinely all there is so far.
                return

            ctx.completeness_caveat = (
                f"Only data from {earliest_covered.date().isoformat()} onward has been fully "
                f"imported so far - the rest of the requested range is still being processed."
            )
