import logging
import uuid

from wi_data_access.graphiti.service import group_id_for_user
from wi_data_access.pipeline import Step

from ..context import IngestionContext

logger = logging.getLogger("wi_ingestion")


class WriteAttendsEdges(Step[IngestionContext]):
    """Deterministically ensures every real calendar attendee has a
    correctly-attributed ATTENDS edge to this episode's Event node -
    written directly via the Neo4j driver, the same "deterministic fact
    over incomplete LLM extraction" pattern already used for the
    "Name <email>" binding fix in processors/calendar.py and for
    WriteSupersedesEdge above.

    Found live (2026-10, complex-query testing): when a calendar event
    has MULTIPLE attendees, Graphiti's own edge extraction can
    misattribute one attendee's ATTENDS fact onto a DIFFERENT attendee's
    Person node - confirmed directly in the graph: a real "Priya Deshmukh
    is attending..." fact ended up as an edge sourced from Victor Hale's
    node, while Priya's own node had zero ATTENDS edges at all. This
    polluted Victor Hale's retrieved context with a fact that wasn't
    about him (plausibly why even a stronger synthesis model still
    under-reported his real second meeting - the context itself was
    already wrong, not just under-synthesized), and left Priya's own
    attendance undiscoverable under her own name entirely.

    We already know the correct, complete attendee list for every
    calendar event (CalendarEvent.attendees, passed straight through via
    ctx.raw_item) - no LLM guessing needed, so this writes the real
    ATTENDS edge directly for each attendee with a known email, naming
    THAT attendee specifically in its own fact text. Deliberately
    additive, like WriteSupersedesEdge: does not remove or correct
    whatever Graphiti's own extraction wrote (right or wrong) - just
    guarantees a correct edge also exists for every real attendee, so
    retrieval always has the right fact available under the right
    person's own node regardless of what Graphiti's own LLM edge
    extraction did. Best-effort: any failure logs and moves on, never
    blocks ingestion.
    """

    async def run(self, ctx: IngestionContext) -> None:
        if ctx.connector_type != "calendar" or not ctx.episode_uuid:
            return
        attendees = (ctx.raw_item or {}).get("attendees") or []
        if not attendees:
            return
        try:
            gs = ctx.graph_service
            group_id = group_id_for_user(ctx.user_id)

            event_records, _, _ = await gs._graphiti.driver.execute_query(
                "MATCH (ep:Episodic {uuid: $episode_uuid})-[:MENTIONS]->(e:Entity) "
                "WHERE 'Event' IN labels(e) "
                "RETURN e.uuid AS uuid, e.name AS name, e.start_time AS start_time",
                episode_uuid=ctx.episode_uuid,
            )
            if not event_records:
                return
            event_uuid = event_records[0]["uuid"]
            event_name = event_records[0]["name"]
            event_start = event_records[0]["start_time"]

            for attendee in attendees:
                email = (attendee.get("email") or "").strip()
                if not email:
                    continue
                name = attendee.get("name") or email

                person_records, _, _ = await gs._graphiti.driver.execute_query(
                    "MATCH (p:Entity {group_id: $group_id}) WHERE 'Person' IN labels(p) "
                    "AND toLower(p.email) = toLower($email) "
                    "RETURN p.uuid AS uuid LIMIT 1",
                    group_id=group_id, email=email,
                )
                if not person_records:
                    # Graphiti never created a Person node for this
                    # attendee at all - nothing to attach a deterministic
                    # edge to; a genuinely separate gap from the one this
                    # step fixes.
                    continue
                person_uuid = person_records[0]["uuid"]

                await gs._graphiti.driver.execute_query(
                    "MATCH (p:Entity {uuid: $person_uuid}), (e:Entity {uuid: $event_uuid}) "
                    "MERGE (p)-[rel:RELATES_TO {name: 'ATTENDS'}]->(e) "
                    "ON CREATE SET rel.uuid = $edge_uuid, rel.group_id = $group_id, "
                    "rel.fact = $fact, rel.created_at = datetime(), "
                    "rel.valid_at = $valid_at, rel.episodes = [$episode_uuid]",
                    person_uuid=person_uuid, event_uuid=event_uuid,
                    edge_uuid=str(uuid.uuid4()), group_id=group_id,
                    fact=f"{name} is attending {event_name}.",
                    valid_at=event_start, episode_uuid=ctx.episode_uuid,
                )
        except Exception:
            logger.exception("WriteAttendsEdges failed, continuing without it")
