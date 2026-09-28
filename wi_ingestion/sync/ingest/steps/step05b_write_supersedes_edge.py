import logging
import re
from datetime import datetime

from wi_data_access.graphiti.service import group_id_for_user
from wi_data_access.pipeline import Step

from ..context import IngestionContext

logger = logging.getLogger("wi_ingestion")

# Matches wi_super_root/query/structured/events.py's own _START_TIME_RE
# exactly - every calendar episode's content includes this line verbatim
# (see wi_ingestion/processors/calendar.py: f"Start: {start_time}").
# Duplicated rather than imported since wi_ingestion and wi_super_root are
# separate services with no shared import path for this.
_START_TIME_RE = re.compile(r"^Start:\s*(.+)$", re.MULTILINE)


def _normalize_start_time(raw: str) -> str:
    try:
        return datetime.fromisoformat(raw.strip()).isoformat()
    except ValueError:
        return raw.strip()


class WriteSupersedesEdge(Step[IngestionContext]):
    """When a calendar event's start_time genuinely changed on this sync
    (see persistence.persist_calendar_event's _rescheduled_from), writes a
    real (new episode)-[:SUPERSEDES]->(old episode) edge directly via the
    Neo4j driver - the design doc's "invalidate/link SUPERSEDES, don't
    delete" bi-temporal pattern, as real graph structure instead of only
    ever being reconstructed at query time.

    Deliberately additive, not a replacement: wi_super_root/query/
    structured/events.py's compute_event_history_result still works the
    same way it does today (re-deriving history by scanning raw episode
    content) and is untouched by this - it's already verified correct.
    This step only means the graph ALSO carries the relationship
    explicitly, for whatever future use wants to read SUPERSEDES edges
    directly instead of re-deriving them. Best-effort by design: on any
    failure (old episode not found, driver error), logs and moves on -
    never blocks or fails ingestion over this.
    """

    async def run(self, ctx: IngestionContext) -> None:
        if ctx.connector_type != "calendar" or not ctx.rescheduled_from or not ctx.episode_uuid:
            return
        try:
            title = (ctx.processed or {}).get("title")
            if not title:
                return
            target_iso = _normalize_start_time(ctx.rescheduled_from.isoformat())

            gs = ctx.graph_service
            group_id = group_id_for_user(ctx.user_id)
            records, _, _ = await gs._graphiti.driver.execute_query(
                "MATCH (ep:Episodic {group_id: $group_id, name: $name}) "
                "WHERE ep.uuid <> $new_uuid "
                "RETURN ep.uuid AS uuid, ep.content AS content",
                group_id=group_id, name=title, new_uuid=ctx.episode_uuid,
            )
            old_uuid = None
            for record in records:
                match = _START_TIME_RE.search(record["content"] or "")
                if match and _normalize_start_time(match.group(1)) == target_iso:
                    old_uuid = record["uuid"]
                    break
            if old_uuid is None:
                logger.warning(
                    "WriteSupersedesEdge: no prior episode found matching the previous start "
                    "time for %r - skipping (compute_event_history_result is unaffected)", title,
                )
                return

            await gs._graphiti.driver.execute_query(
                "MATCH (new:Episodic {uuid: $new_uuid}), (old:Episodic {uuid: $old_uuid}) "
                "MERGE (new)-[:SUPERSEDES]->(old)",
                new_uuid=ctx.episode_uuid, old_uuid=old_uuid,
            )
        except Exception:
            logger.exception("WriteSupersedesEdge failed, continuing without it")
