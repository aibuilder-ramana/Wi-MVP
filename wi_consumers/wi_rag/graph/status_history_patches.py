"""Monkeypatch: Shipment.status and Commitment.status are flat,
single-value attributes, and graphiti_core's own per-episode attribute
re-extraction doesn't reliably update them across episodes - confirmed
live (2026-10): a real Shipment's status stayed "shipped" after a LATER
episode's own text literally said "delivered." Entity resolution and
graph writes for that second episode were all correct (same node,
correctly resolved) - the attribute itself just never advanced.

Inspired directly by reviewing Instinct's (supermemory.ai) file-based
memory architecture: its design writes a dated correction when a fact
changes, rather than silently overwriting the old value in place, so
the change itself is a visible, timestamped event, not just a value
that quietly flipped. This applies the same idea here: rather than
trusting the LLM's own re-extraction to notice and correctly apply a
status change (confirmed unreliable above), this reads the literal
episode text directly after each add_episode call completes -
deterministic fact over incomplete LLM re-extraction, the same
principle used throughout this codebase (wi_connectors/topics.py,
sync/steps.py's ExtractTopics step's ledger, the calendar processor's explicit
"Name <email>" binding) - and if a DIFFERENT valid status word for that
entity type is literally present in the episode's own text, writes it
as the new current value plus an explicit, dated history entry.

Forward-looking only, same as dedup_patches.py's backfill note: this
fixes future episodes, it does not retroactively correct a status
already stuck stale from before this patch existed.

Why status_history is a bare top-level node property, not a key inside
node.attributes: same reasoning as dedup_patches.py's
resolution_confidence flag. `status` itself is a declared Pydantic
field on Shipment/Commitment, so graphiti_core's own save path keeps
writing it regardless; `status_history` is not declared anywhere, and
would be silently wiped by the node's own later full-property-replacement
save (`SET n = $entity_data`) if it were ever set as a key inside
attributes instead.

Hooks Graphiti.add_episode directly, composing with dedup_patches.py's
own wrapper of the same method (each patch module captures and wraps
whatever is currently bound at ITS OWN import time, so both apply
regardless of import order - see that module's own docstring for the
late-binding mechanism this relies on). Unlike that module, no
buffering is needed here: the episode and its MENTIONS edges are fully
persisted by the time add_episode returns, so this reads real, already-
saved graph state in one pass rather than needing to defer a write
until after some later save step.

Import this module once, before any add_episode call, to apply the
patch - GraphService does this at import time (see service.py).
"""
import json
import logging
from datetime import UTC, datetime, timezone
from typing import Any

import graphiti_core

logger = logging.getLogger(__name__)

_original_add_episode = graphiti_core.Graphiti.add_episode

# Each list is the real lifecycle order for that entity type's `status`
# field (see ontology.py's own field descriptions) - used to pick the
# most-advanced stage literally mentioned when an episode's text happens
# to restate more than one (e.g. a recap), not just whichever appears
# first in the text.
_STATUS_VALUES_BY_LABEL = {
    "Shipment": ["ordered", "shipped", "out_for_delivery", "delivered"],
    "Commitment": ["open", "overdue", "done"],
}


def _mentions_status(content_lower: str, value: str) -> bool:
    return value in content_lower or value.replace("_", " ") in content_lower


async def _record_status_changes(self: Any, episode_uuid: str) -> None:
    for label, values in _STATUS_VALUES_BY_LABEL.items():
        records, _, _ = await self.driver.execute_query(
            f"""
            MATCH (ep:Episodic {{uuid: $episode_uuid}})-[:MENTIONS]->(n:Entity)
            WHERE '{label}' IN labels(n)
            RETURN n.uuid AS uuid, n.status AS status, ep.content AS content
            """,
            episode_uuid=episode_uuid,
        )
        for r in records:
            content_lower = (r["content"] or "").lower()
            current_status = (r["status"] or "").lower()
            mentioned = [v for v in values if _mentions_status(content_lower, v)]
            if not mentioned:
                continue
            # Most-advanced stage literally present, if it's actually a
            # change from what's already stored - never regress to an
            # earlier stage just because this episode's text happens to
            # also restate it in passing (e.g. "as mentioned, it shipped
            # on the 3rd, and it was delivered today" should land on
            # "delivered", not "shipped").
            new_status = max(mentioned, key=values.index)
            if new_status == current_status:
                continue

            entry = json.dumps({
                "status": new_status,
                "episode_uuid": episode_uuid,
                "observed_at": datetime.now(UTC).isoformat(),
            })
            try:
                await self.driver.execute_query(
                    "MATCH (n:Entity {uuid: $uuid}) "
                    "SET n.status = $new_status, "
                    "n.status_history = coalesce(n.status_history, []) + [$entry]",
                    uuid=r["uuid"], new_status=new_status, entry=entry,
                )
            except Exception:
                logger.exception(
                    "status_history_patches: failed to record status change for %s", r["uuid"],
                )


async def _add_episode_with_status_history(self: Any, *args: Any, **kwargs: Any) -> Any:
    result = await _original_add_episode(self, *args, **kwargs)
    try:
        await _record_status_changes(self, result.episode.uuid)
    except Exception:
        logger.exception("status_history_patches: post-episode status check failed")
    return result


graphiti_core.Graphiti.add_episode = _add_episode_with_status_history  # type: ignore[method-assign]  # deliberate patch, see module docstring
