from typing import List

from wi_data_access.graphiti import get_graph_service
from wi_data_access.pipeline import Step

from ...config import get_settings
from ..context import QueryContext


class BuildContextSections(Step[QueryContext]):
    """Builds ctx.facts/entities/messages from ctx.results - RetrieveByKeyword
    and RetrieveByDateRange apply no cap of their own (unlike
    RetrieveFallbackRankedSearch, which already reranks down to
    max_facts_in_reply), so a broad, unfiltered match (e.g. "what emails
    did I get in August" - 200 episodes, no keyword/category to narrow it)
    reaches this step still at full size. Found live 2026-09: with 200
    items to describe and only synthesize_max_tokens=300 to work with, the
    synthesis call's response gets cut off before a valid closing brace on
    every attempt, exhausting all retries and silently returning NOT_FOUND
    for a question that had plenty of real, matching data. Capping here
    (not at the retrieval steps themselves) keeps every step's own result
    set intact for anything else that might read it, and reuses the same
    limit already tuned for the same purpose in step04.

    This is a naive first-N truncation, not a relevance-ranked one, since
    neither RetrieveByKeyword's substring match nor RetrieveByDateRange's
    date filter scores results by relevance the way the fallback path's
    cross-encoder rerank does - a real fix would rank before capping, but
    a bounded, deterministic answer beats a guaranteed failure.
    """

    async def run(self, ctx: QueryContext) -> None:
        if ctx.results is None:
            return
        graph = get_graph_service()
        results = ctx.results
        cap = get_settings().query.max_facts_in_reply

        all_episode_uuids = {e for edge in results.edges for e in (edge.episodes or [])}
        episode_names = (
            await graph.get_episode_names(list(all_episode_uuids)) if all_episode_uuids else {}
        )

        facts: List[str] = []
        seen = set()
        for edge in results.edges:
            if edge.invalid_at is not None:
                continue
            fact = edge.fact
            if fact in seen:
                continue
            seen.add(fact)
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
            facts.append(fact)
        ctx.facts = facts[:cap]

        entity_episode_names = (
            await graph.get_entity_episode_names([node.uuid for node in results.nodes])
            if results.nodes
            else {}
        )

        entities: List[str] = []
        seen_entities = set()
        for node in results.nodes:
            if not node.summary or node.name in seen_entities:
                continue
            seen_entities.add(node.name)
            entity = f"{node.name}: {node.summary}"
            sources = set(entity_episode_names.get(node.uuid) or [])
            if sources:
                entity = f"{entity} (source: {'; '.join(sorted(sources))})"
            entities.append(entity)
        ctx.entities = entities[:cap]

        ctx.messages = [f"{episode.name}: {episode.content}" for episode in results.episodes][:cap]

        ctx.communities = [
            f"{community.name}: {community.summary}"
            for community in results.communities
            if community.summary
        ]
