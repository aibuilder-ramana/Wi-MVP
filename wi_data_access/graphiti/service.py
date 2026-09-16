"""See /ARCHITECTURE.md (repo root) for design rationale."""
import asyncio
import uuid
from datetime import datetime
from typing import Dict, List, Optional

from graphiti_core import Graphiti
from graphiti_core.driver.neo4j_driver import Neo4jDriver
from graphiti_core.edges import EntityEdge
from graphiti_core.graphiti import AddEpisodeResults
from graphiti_core.nodes import EntityNode, EpisodeType, EpisodicNode
from graphiti_core.search.search_config import SearchResults
from graphiti_core.search.search_config_recipes import COMBINED_HYBRID_SEARCH_CROSS_ENCODER
from llm_gateway.clients import get_embeddings

from ..config import get_settings
from .embedder_adapter import GatewaySDKEmbedder
from .llm_adapter import GatewaySDKLLMClient
from .reranker import GatewayRerankerClient


async def _empty() -> list:
    return []


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def group_id_for_user(user_id: uuid.UUID | str) -> str:
    return f"user-{user_id}"


class GraphService:
    def __init__(self):
        settings = get_settings()

        driver = Neo4jDriver(
            uri=settings.neo4j.uri,
            user=settings.neo4j.user,
            password=settings.neo4j.password,
            database=settings.neo4j.database,
        )
        self._graphiti = Graphiti(
            graph_driver=driver,
            llm_client=GatewaySDKLLMClient(),
            embedder=GatewaySDKEmbedder(),
            cross_encoder=GatewayRerankerClient(),
        )
        self._initialized = False

    async def initialize(self) -> None:
        if not self._initialized:
            await self._graphiti.build_indices_and_constraints()
            self._initialized = True

    async def add_episode(
        self,
        user_id: uuid.UUID,
        name: str,
        episode_body: str,
        source_description: str,
        reference_time: datetime,
        source: EpisodeType = EpisodeType.text,
    ) -> AddEpisodeResults:
        return await self._graphiti.add_episode(
            name=name,
            episode_body=episode_body,
            source_description=source_description,
            reference_time=reference_time,
            source=source,
            group_id=group_id_for_user(user_id),
        )

    async def search(
        self,
        user_id: uuid.UUID,
        query: str,
        num_results: int = 10,
    ) -> SearchResults:
        config = COMBINED_HYBRID_SEARCH_CROSS_ENCODER.model_copy(deep=True)
        config.limit = num_results
        return await self._graphiti.search_(
            query=query, config=config, group_ids=[group_id_for_user(user_id)]
        )

    async def search_by_keyword(
        self,
        user_id: uuid.UUID,
        keyword: str,
        question: str,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
    ) -> SearchResults:
        group_id = group_id_for_user(user_id)
        date_clauses = []
        params = {
            "group_id": group_id,
            "keyword": keyword,
            "limit": get_settings().graphiti.keyword_search_episode_limit,
        }
        if since is not None:
            date_clauses.append("ep.valid_at >= $since")
            params["since"] = since
        if until is not None:
            date_clauses.append("ep.valid_at < $until")
            params["until"] = until
        date_filter = (" AND " + " AND ".join(date_clauses)) if date_clauses else ""

        episode_records, _, _ = await self._graphiti.driver.execute_query(
            f"""
            MATCH (ep:Episodic {{group_id: $group_id}})
            WHERE (toLower(ep.name) CONTAINS toLower($keyword)
               OR toLower(ep.source_description) CONTAINS toLower($keyword)
               OR toLower(ep.content) CONTAINS toLower($keyword)){date_filter}
            RETURN ep.uuid AS uuid
            LIMIT $limit
            """,
            **params,
        )
        episode_uuids = [record["uuid"] for record in episode_records]
        if not episode_uuids:
            return SearchResults(edges=[], nodes=[])

        edge_records, node_records, episodes = await asyncio.gather(
            self._graphiti.driver.execute_query(
                """
                MATCH (:Entity)-[r:RELATES_TO {group_id: $group_id}]-(:Entity)
                WHERE any(episode_uuid IN r.episodes WHERE episode_uuid IN $episode_uuids)
                RETURN DISTINCT r.uuid AS uuid
                """,
                group_id=group_id,
                episode_uuids=episode_uuids,
            ),
            self._graphiti.driver.execute_query(
                """
                MATCH (ep:Episodic)-[:MENTIONS]->(n:Entity {group_id: $group_id})
                WHERE ep.uuid IN $episode_uuids
                RETURN DISTINCT n.uuid AS uuid
                """,
                group_id=group_id,
                episode_uuids=episode_uuids,
            ),
            EpisodicNode.get_by_uuids(self._graphiti.driver, episode_uuids),
        )
        edge_uuids = [record["uuid"] for record in edge_records[0]]
        node_uuids = [record["uuid"] for record in node_records[0]]

        edges, nodes = await asyncio.gather(
            EntityEdge.get_by_uuids(self._graphiti.driver, edge_uuids) if edge_uuids else _empty(),
            EntityNode.get_by_uuids(self._graphiti.driver, node_uuids) if node_uuids else _empty(),
        )

        return await self._filter_by_relevance(question, edges, nodes, episodes)

    async def _filter_by_relevance(
        self,
        question: str,
        edges: List[EntityEdge],
        nodes: List[EntityNode],
        episodes: List[EpisodicNode],
    ) -> SearchResults:
        min_similarity = get_settings().graphiti.keyword_search_min_cosine_similarity

        edge_passages = [edge.fact for edge in edges]
        node_passages = [f"{node.name}: {node.summary}" for node in nodes]
        episode_passages = [f"{episode.name}: {episode.content}" for episode in episodes]

        if not edge_passages and not node_passages and not episode_passages:
            return SearchResults(edges=[], nodes=[], episodes=[])

        all_embeddings, _ = await get_embeddings(
            [question, *edge_passages, *node_passages, *episode_passages]
        )
        question_embedding, rest = all_embeddings[0], all_embeddings[1:]
        edge_embeddings, rest = rest[: len(edge_passages)], rest[len(edge_passages) :]
        node_embeddings, rest = rest[: len(node_passages)], rest[len(node_passages) :]
        episode_embeddings = rest[: len(episode_passages)]

        filtered_edges = [
            edge for edge, embedding in zip(edges, edge_embeddings)
            if _cosine_similarity(question_embedding, embedding) >= min_similarity
        ]
        filtered_nodes = [
            node for node, embedding in zip(nodes, node_embeddings)
            if _cosine_similarity(question_embedding, embedding) >= min_similarity
        ]
        episode_top_k = get_settings().graphiti.keyword_search_episode_top_k
        scored_episodes = sorted(
            (
                (_cosine_similarity(question_embedding, embedding), episode)
                for episode, embedding in zip(episodes, episode_embeddings)
            ),
            key=lambda item: item[0],
            reverse=True,
        )
        filtered_episodes = [episode for _, episode in scored_episodes[:episode_top_k]]

        return SearchResults(edges=filtered_edges, nodes=filtered_nodes, episodes=filtered_episodes)

    async def get_episode_names(self, episode_uuids: List[str]) -> Dict[str, str]:
        if not episode_uuids:
            return {}
        nodes = await EpisodicNode.get_by_uuids(self._graphiti.driver, episode_uuids)
        return {node.uuid: node.name for node in nodes}

    async def get_entity_episode_names(self, entity_uuids: List[str]) -> Dict[str, List[str]]:
        if not entity_uuids:
            return {}
        results = await asyncio.gather(
            *(
                EpisodicNode.get_by_entity_node_uuid(self._graphiti.driver, entity_uuid)
                for entity_uuid in entity_uuids
            )
        )
        return {
            entity_uuid: [ep.name for ep in episodes]
            for entity_uuid, episodes in zip(entity_uuids, results)
        }

    async def delete_user(self, user_id: uuid.UUID) -> None:
        await self._graphiti.driver.execute_query(
            "MATCH (n {group_id: $group_id}) DETACH DELETE n",
            group_id=group_id_for_user(user_id),
        )

    async def delete_episodes_before(self, user_id: uuid.UUID, cutoff: datetime) -> Dict[str, int]:
        group_id = group_id_for_user(user_id)
        episode_result, _, _ = await self._graphiti.driver.execute_query(
            """
            MATCH (ep:Episodic {group_id: $group_id})
            WHERE ep.valid_at < $cutoff
            WITH ep, ep.uuid AS uuid
            DETACH DELETE ep
            RETURN count(uuid) AS deleted
            """,
            group_id=group_id,
            cutoff=cutoff,
        )
        orphan_result, _, _ = await self._graphiti.driver.execute_query(
            """
            MATCH (n:Entity {group_id: $group_id})
            WHERE NOT (:Episodic)-[:MENTIONS]->(n)
            WITH n, n.uuid AS uuid
            DETACH DELETE n
            RETURN count(uuid) AS deleted
            """,
            group_id=group_id,
        )
        return {
            "episodes_deleted": episode_result[0]["deleted"],
            "orphaned_entities_deleted": orphan_result[0]["deleted"],
        }

    async def close(self) -> None:
        await self._graphiti.close()


graph_service = GraphService()


def get_graph_service() -> GraphService:
    return graph_service
