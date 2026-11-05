"""Supplementary topic detection - a narrow, dedicated LLM call (same
pattern as wi_connectors/topics/extractor.py, never regex - see that module's
own docstring for why) that runs only when the main add_episode extraction
found no Topic entity at all for an episode.

Confirmed live (scale test, 2026-09): a purely transactional email with no
explicit "hobby"/"interest" language ("Your registration for the Thai
cooking class is confirmed") never produces a Topic entity from the main
extraction call, even with an explicit custom_extraction_instructions nudge
and a worked example matching that exact shape - two rounds of prompt-level
fixes on the shared extract_text call did not close this gap. A second,
narrow call whose only job is "does this describe a topic, and what is it"
is the same fix shape already validated for this exact problem class
elsewhere in this codebase.

Writes directly into the graph (a real Topic node + an ABOUT edge to the
most relevant already-extracted entity) rather than a side table nothing
reads - the whole point is that a query against the graph should see it.
"""
from typing import Any, List, Optional

from graphiti_core.edges import EntityEdge
from graphiti_core.nodes import EntityNode
from graphiti_core.prompts.models import Message
from graphiti_core.utils.datetime_utils import utc_now
from pydantic import BaseModel, Field

from .ontology import EDGE_TYPE_MAP

_SYSTEM_PROMPT = (
    "You detect whether a short message describes a topic - a general "
    "subject, activity, hobby, or interest (e.g. \"cooking\", \"road "
    "cycling\", \"tax planning\") - even when the message itself is purely "
    "transactional (a registration confirmation, a receipt, a reminder) "
    "with no explicit \"hobby\" or \"interest\" language."
)


class DetectedTopic(BaseModel):
    topic: Optional[str] = Field(
        None,
        description="The specific topic/activity this message is about, in its most specific "
        "form (e.g. 'cooking' not 'food', 'road cycling' not 'sports'). Null if the message "
        "genuinely has no identifiable topic/activity - do not force one.",
    )


async def _detect_topic(llm_client: Any, episode_content: str) -> Optional[str]:
    response = await llm_client.generate_response(
        [
            Message(role="system", content=_SYSTEM_PROMPT),
            Message(role="user", content=episode_content),
        ],
        response_model=DetectedTopic,
        prompt_name="topic_backfill.detect",
    )
    topic = DetectedTopic(**response).topic
    return topic.strip() if topic and topic.strip() else None


def _find_about_anchor(nodes: List[EntityNode]) -> Optional[EntityNode]:
    """Pick the first resolved node whose specific type is a valid ABOUT
    source per our own EDGE_TYPE_MAP - matches how a real ABOUT edge from
    the main extraction call would have been typed, rather than inventing
    an untyped pairing.
    """
    for node in nodes:
        specific_labels = [label for label in node.labels if label != "Entity"]
        for label in specific_labels:
            if "ABOUT" in EDGE_TYPE_MAP.get((label, "Topic"), []):
                return node
    return None


async def ensure_topic_captured(
    graphiti: Any,
    episode: Any,
    resolved_nodes: List[EntityNode],
    group_id: str,
) -> None:
    if any("Topic" in node.labels for node in resolved_nodes):
        return  # main extraction already caught a topic - nothing to backfill

    topic_name = await _detect_topic(graphiti.llm_client, episode.content)
    if not topic_name:
        return

    anchor = _find_about_anchor(resolved_nodes)
    if anchor is None:
        return  # nothing in this episode can legally carry an ABOUT edge

    from graphiti_core.utils.maintenance.node_operations import resolve_extracted_nodes
    from .ontology import ENTITY_TYPES

    candidate = EntityNode(
        name=topic_name, group_id=group_id, labels=["Entity", "Topic"],
        summary="", created_at=utc_now(),
    )
    nodes, _, _ = await resolve_extracted_nodes(
        graphiti.clients, [candidate], episode, [], entity_types=ENTITY_TYPES,
    )
    topic_node = nodes[0]
    await topic_node.generate_name_embedding(graphiti.embedder)
    await topic_node.save(graphiti.driver)

    edge = EntityEdge(
        source_node_uuid=anchor.uuid,
        target_node_uuid=topic_node.uuid,
        name="ABOUT",
        group_id=group_id,
        fact=f"{anchor.name} is about {topic_name}.",
        episodes=[episode.uuid],
        created_at=utc_now(),
        valid_at=episode.valid_at,
    )
    await edge.generate_embedding(graphiti.embedder)
    await edge.save(graphiti.driver)
