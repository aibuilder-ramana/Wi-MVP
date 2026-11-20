from typing import List

from graphiti_core.edges import EntityEdge
from graphiti_core.nodes import EntityNode

from wi_common.pipeline import Step
from wi_rag.graph import get_graph_service

from ..context import QueryContext


class BuildContextSections(Step[QueryContext]):
    """Builds ctx.facts/entities/messages from ctx.results - passes
    everything retrieval found through to the synthesis LLM, uncapped.

    This step used to truncate each section to max_facts_in_reply (a
    naive first-N slice, not a relevance-ranked one, since neither
    RetrieveByKeyword's substring match nor RetrieveByDateRange's date
    filter scores results the way the fallback path's cosine rerank
    does) - explicitly reverted per user direction (2026-10): don't let
    a fixed limit on data pulled from the knowledge graph decide what
    the LLM even gets to see: give the synthesis step everything that
    was actually retrieved and let IT judge relevance, rather than an
    arbitrary earlier cutoff silently deciding on its behalf. The
    tradeoff this reintroduces - a sufficiently broad, unfiltered match
    (e.g. "what emails did I get in August" with no keyword to narrow
    it) can hand synthesis a very large context - is addressed by
    raising synthesize_max_tokens (see QueryConfig) rather than by
    capping the input back down.
    """

    async def run(self, ctx: QueryContext) -> None:
        if ctx.results is None:
            return
        graph = get_graph_service()
        results = ctx.results

        all_episode_uuids = {e for edge in results.edges for e in (edge.episodes or [])}
        episode_names = (
            await graph.get_episode_names(list(all_episode_uuids)) if all_episode_uuids else {}
        )
        ctx.facts = _facts(results.edges, episode_names)

        entity_episode_names = (
            await graph.get_entity_episode_names([node.uuid for node in results.nodes])
            if results.nodes
            else {}
        )
        ctx.entities = _entities(results.nodes, entity_episode_names)

        ctx.messages = [f"{episode.name}: {episode.content}" for episode in results.episodes]

        ctx.communities = [
            f"{community.name}: {community.summary}"
            for community in results.communities
            if community.summary
        ]


def _annotated_fact(edge: EntityEdge, episode_names: dict[str, str]) -> str:
    """The fact, with its sources, date and typed attributes in brackets."""
    fact = edge.fact
    annotations = []
    sources = {episode_names[e] for e in (edge.episodes or []) if e in episode_names}
    if sources:
        annotations.append(f"source: {'; '.join(sorted(sources))}")
    if edge.valid_at:
        annotations.append(f"date: {edge.valid_at.date().isoformat()}")
    # Typed edge attributes (e.g. PAID's amount/currency/transaction_type) -
    # without this, a fact like an amount only ever exists as prose the
    # synthesis LLM has to re-parse and re-count every time, which was
    # confirmed live to produce a wrong count on one of two identical
    # count questions. Surfacing the real value directly gives synthesis
    # something exact to read instead of re-deriving it from text.
    for key, value in (edge.attributes or {}).items():
        if value not in (None, ""):
            annotations.append(f"{key}: {value}")
    if annotations:
        fact = f"{fact} ({'; '.join(annotations)})"
    return fact


def _facts(edges: list[EntityEdge], episode_names: dict[str, str]) -> list[str]:
    """Each still-valid fact once, annotated."""
    facts: list[str] = []
    seen: set[str] = set()
    for edge in edges:
        if edge.invalid_at is not None or edge.fact in seen:
            continue
        seen.add(edge.fact)
        facts.append(_annotated_fact(edge, episode_names))
    return facts


def _entities(nodes: list[EntityNode], entity_episode_names: dict[str, list[str]]) -> list[str]:
    """Each summarised entity once (by name), with its sources."""
    entities: list[str] = []
    seen_entities: set[str] = set()
    for node in nodes:
        if not node.summary or node.name in seen_entities:
            continue
        seen_entities.add(node.name)
        entity = f"{node.name}: {node.summary}"
        sources = set(entity_episode_names.get(node.uuid) or [])
        if sources:
            entity = f"{entity} (source: {'; '.join(sorted(sources))})"
        entities.append(entity)
    return entities
