"""Review-queue surfacing for low-confidence entity-resolution merges
(Phase 2 of the entity-resolution hardening plan - see dedup_patches.py's
"Fourth patch" docstring section for the write-side half of this).

dedup_patches.py flags a Person/Event/Organization/Transaction/Shipment
merge as resolution_confidence="name_only" whenever the LLM's dedupe
prompt merged two nodes with NOTHING on file to corroborate the decision
(no stored email/date/domain/reference/tracking number at all yet) -
not wrong, necessarily, just unverified, the weakest of graphiti_core's
own identity tiers (name alone). Those merges were previously
indistinguishable from a truly corroborated one once written to the
graph. This module is what makes them visible again, so a person can
look at the short list and decide for themselves rather than the system
silently trusting its own weakest signal forever.
"""
import uuid
from typing import Dict

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user

# Every label dedup_patches.py's _CORROBORATION_BY_LABEL can flag -
# kept as a plain list here (not imported from dedup_patches.py) to
# avoid this query module depending on that ingestion-side monkeypatch
# module at all; the two sides only agree by convention (the property
# name and its two possible values), not by import.
_FLAGGABLE_LABELS = ["Person", "Event", "Organization", "Transaction", "Shipment"]


async def list_low_confidence_entities(user_id: uuid.UUID) -> Dict:
    """Every entity currently flagged resolution_confidence="name_only" -
    a merge the LLM made with nothing on file to check it against, not
    yet confirmed OR contradicted by anything since. Ordered most-recently
    flagged first, since a long-flagged entry that was never contradicted
    by a later episode is itself a weak positive signal the merge was
    probably fine - newer flags are the ones most worth a human glance.
    """
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(user_id)

    records, _, _ = await gs._graphiti.driver.execute_query(
        """
        MATCH (n:Entity {group_id: $group_id})
        WHERE n.resolution_confidence = 'name_only'
          AND any(label IN $labels WHERE label IN labels(n))
        RETURN n.uuid AS uuid, n.name AS name, labels(n) AS labels,
               n.resolution_flagged_episode AS episode_uuid,
               n.resolution_flagged_at AS flagged_at
        ORDER BY n.resolution_flagged_at DESC
        """,
        group_id=group_id, labels=_FLAGGABLE_LABELS,
    )

    entities = []
    for r in records:
        entity_label = next((l for l in r["labels"] if l in _FLAGGABLE_LABELS), "Entity")
        entities.append({
            "name": r["name"],
            "type": entity_label,
            "uuid": r["uuid"],
            "flagged_at": str(r["flagged_at"]) if r["flagged_at"] else None,
            "episode_uuid": r["episode_uuid"],
        })

    return {"count": len(entities), "entities": entities}
