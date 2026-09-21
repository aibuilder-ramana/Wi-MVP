from typing import List

from wi_data_access.graphiti import get_graph_service
from wi_data_access.pipeline import Step

from ..context import QueryContext


class BuildContextSections(Step[QueryContext]):
    async def run(self, ctx: QueryContext) -> None:
        if ctx.results is None:
            return
        graph = get_graph_service()
        results = ctx.results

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
            if annotations:
                fact = f"{fact} ({'; '.join(annotations)})"
            facts.append(fact)
        ctx.facts = facts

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
        ctx.entities = entities

        ctx.messages = [f"{episode.name}: {episode.content}" for episode in results.episodes]

        ctx.communities = [
            f"{community.name}: {community.summary}"
            for community in results.communities
            if community.summary
        ]
