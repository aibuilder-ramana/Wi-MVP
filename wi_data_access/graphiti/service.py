"""See /ARCHITECTURE.md (repo root) for design rationale."""
import asyncio
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from graphiti_core import Graphiti
from graphiti_core.driver.neo4j_driver import Neo4jDriver
from graphiti_core.edges import EntityEdge
from graphiti_core.graphiti import AddEpisodeResults
from graphiti_core.nodes import EntityNode, EpisodeType, EpisodicNode
from graphiti_core.search.search_config import SearchResults
from graphiti_core.search.search_config_recipes import COMBINED_HYBRID_SEARCH_CROSS_ENCODER
from graphiti_core.search.search_filters import SearchFilters
from llm_gateway.clients import get_embeddings

from ..config import get_settings
from .embedder_adapter import GatewaySDKEmbedder
from .llm_adapter import GatewaySDKLLMClient
from .ontology import EDGE_TYPE_MAP, EDGE_TYPES, ENTITY_TYPES
from .reranker import GatewayRerankerClient


async def _empty() -> list:
    return []


# A per-minute token-rate-limit hit (openai.RateLimitError) mid-extraction
# used to just fail the whole add_episode call - confirmed against a real
# account under sustained load: 70 of 200 real episodes lost this way in
# one run, worsening as the graph grows (each dedup comparison touches more
# existing entities, so later episodes use more tokens per call). The
# bucket is per-minute, so a full 60s wait is what actually clears it -
# the sub-second wait the error itself suggests is for a different,
# already-draining case, not a bucket that's fully spent. attempts=3 (2
# minutes of retry budget) still lost 5/200 episodes to throttling that
# stayed saturated longer than that - raised to 6 (5 minutes of budget).
async def _retry_on_rate_limit(coro_fn, *, attempts: int = 6):
    import openai

    for attempt in range(attempts):
        try:
            return await coro_fn()
        except openai.RateLimitError:
            if attempt == attempts - 1:
                raise
            await asyncio.sleep(60)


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
        return await _retry_on_rate_limit(lambda: self._graphiti.add_episode(
            name=name,
            episode_body=episode_body,
            source_description=source_description,
            reference_time=reference_time,
            source=source,
            group_id=group_id_for_user(user_id),
            entity_types=ENTITY_TYPES,
            edge_types=EDGE_TYPES,
            edge_type_map=EDGE_TYPE_MAP,
            # graphiti-core 0.30.2's incremental community update
            # (`communities, community_edges = await semaphore_gather(...)`
            # in graphiti_core/graphiti.py) unpacks a list with one result
            # per extracted entity into exactly 2 variables - it only works
            # by coincidence when an episode extracts exactly 2 entities,
            # and raises ValueError("too many values to unpack") for any
            # other count. Off until that's fixed upstream; the periodic
            # full build_communities() rebuild (see orchestration/scheduler.py)
            # is already this app's source of truth for communities anyway.
            update_communities=False,
        ))

    async def build_communities(self, group_ids: Optional[List[str]] = None) -> Dict[str, int]:
        """Full community rebuild - see wi_ingestion.orchestration.scheduler's
        nightly cron entry point. update_communities=True on add_episode
        above keeps communities incrementally current between rebuilds via
        label propagation, but Graphiti's own docs say that drifts from
        optimal grouping over time and recommend a periodic full rebuild.
        """
        nodes, edges = await self._graphiti.build_communities(group_ids=group_ids)
        return {"communities": len(nodes), "community_edges": len(edges)}

    async def search(
        self,
        user_id: uuid.UUID,
        query: str,
        num_results: int = 10,
        node_labels: Optional[List[str]] = None,
    ) -> SearchResults:
        config = COMBINED_HYBRID_SEARCH_CROSS_ENCODER.model_copy(deep=True)
        config.limit = num_results
        search_filter = SearchFilters(node_labels=node_labels) if node_labels else None
        return await self._graphiti.search_(
            query=query,
            config=config,
            group_ids=[group_id_for_user(user_id)],
            search_filter=search_filter,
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

        llm_cfg = get_settings().llm
        all_embeddings, _ = await get_embeddings(
            [question, *edge_passages, *node_passages, *episode_passages],
            llm_cfg.embedding_api_key, llm_cfg.embedding_model,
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

    async def get_graph_stats(self, group_id: Optional[str] = None) -> Dict[str, Any]:
        """group_id, when given, scopes every count to one user's own data
        (see group_id_for_user) instead of the whole graph - the dashboard's
        per-user detail view uses this so "entities by type" etc. reflect
        just that user, not everyone.
        """
        node_filter = "{group_id: $group_id}" if group_id else ""
        rel_filter = "{group_id: $group_id}" if group_id else ""
        params = {"group_id": group_id} if group_id else {}
        totals, _, _ = await self._graphiti.driver.execute_query(
            f"""
            OPTIONAL MATCH (n {node_filter}) WITH count(n) AS nodes
            OPTIONAL MATCH ()-[r {rel_filter}]->() WITH nodes, count(r) AS edges
            OPTIONAL MATCH (ep:Episodic {node_filter}) WITH nodes, edges, count(ep) AS episodes
            OPTIONAL MATCH (c:Community {node_filter}) RETURN nodes, edges, episodes, count(c) AS communities
            """,
            **params,
        )
        by_type, _, _ = await self._graphiti.driver.execute_query(
            f"""
            MATCH (n:Entity {node_filter})
            UNWIND [l IN labels(n) WHERE l <> 'Entity'] AS entity_type
            RETURN entity_type, count(*) AS count
            ORDER BY count DESC
            """,
            **params,
        )
        node_dims, _, _ = await self._graphiti.driver.execute_query(
            "MATCH (n) WHERE n.name_embedding IS NOT NULL RETURN DISTINCT size(n.name_embedding) AS dim"
        )
        edge_dims, _, _ = await self._graphiti.driver.execute_query(
            "MATCH ()-[r]->() WHERE r.fact_embedding IS NOT NULL RETURN DISTINCT size(r.fact_embedding) AS dim"
        )
        node_dims_list = [r["dim"] for r in node_dims]
        edge_dims_list = [r["dim"] for r in edge_dims]
        row = totals[0] if totals else {"nodes": 0, "edges": 0, "episodes": 0, "communities": 0}
        return {
            "total_nodes": row["nodes"],
            "total_edges": row["edges"],
            "total_episodes": row["episodes"],
            "total_communities": row["communities"],
            "entity_type_counts": [dict(r) for r in by_type],
            "node_embedding_dims": node_dims_list,
            "edge_embedding_dims": edge_dims_list,
            "embedding_dims_consistent": len(set(node_dims_list + edge_dims_list)) <= 1,
        }

    async def get_ontology_gaps(self, limit: int = 20, group_id: Optional[str] = None) -> Dict[str, Any]:
        """group_id, when given, scopes gaps to one user's own data instead
        of the whole graph - see get_graph_stats' docstring for why."""
        node_filter = "AND n.group_id = $group_id" if group_id else ""
        rel_filter = "WHERE r.group_id = $group_id" if group_id else ""
        params = {"group_id": group_id} if group_id else {}
        entity_count, _, _ = await self._graphiti.driver.execute_query(
            f"MATCH (n:Entity) WHERE size(labels(n)) = 1 {node_filter} RETURN count(n) AS count",
            **params,
        )
        entity_samples, _, _ = await self._graphiti.driver.execute_query(
            f"""
            MATCH (n:Entity) WHERE size(labels(n)) = 1 {node_filter}
            RETURN n.uuid AS uuid, n.name AS name, n.summary AS summary, n.created_at AS created_at
            ORDER BY n.created_at DESC LIMIT $limit
            """,
            limit=limit, **params,
        )
        edge_count, _, _ = await self._graphiti.driver.execute_query(
            f"MATCH ()-[r:RELATES_TO]->() {rel_filter} RETURN count(r) AS count",
            **params,
        )
        edge_samples, _, _ = await self._graphiti.driver.execute_query(
            f"""
            MATCH ()-[r:RELATES_TO]->() {rel_filter}
            RETURN r.fact AS fact, r.created_at AS created_at
            ORDER BY r.created_at DESC LIMIT $limit
            """,
            limit=limit, **params,
        )
        return {
            "untyped_entity_count": entity_count[0]["count"],
            "untyped_entity_samples": [dict(r) for r in entity_samples],
            "untyped_edge_count": edge_count[0]["count"],
            "untyped_edge_samples": [dict(r) for r in edge_samples],
        }

    async def reclassify_entities(self, entity_uuids: List[str], new_type: str) -> int:
        if new_type not in ENTITY_TYPES:
            raise ValueError(f"Unknown entity type: {new_type}")
        result, _, _ = await self._graphiti.driver.execute_query(
            f"MATCH (n:Entity) WHERE n.uuid IN $uuids SET n:{new_type} RETURN count(n) AS count",
            uuids=entity_uuids,
        )
        return result[0]["count"]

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

    async def delete_episodes_by_source_description(
        self, user_id: uuid.UUID, source_description: str,
    ) -> Dict[str, int]:
        """Same shape as delete_episodes_before, filtered by exact
        source_description instead of a time cutoff - for undoing a
        specific batch of episodes (e.g. synthetic test data tagged with
        its own source_description) without touching anything else in the
        user's graph, including entities/edges genuinely shared with real
        episodes (only orphaned ones - no remaining real episode mentions
        them - are cleaned up).
        """
        group_id = group_id_for_user(user_id)
        episode_result, _, _ = await self._graphiti.driver.execute_query(
            """
            MATCH (ep:Episodic {group_id: $group_id, source_description: $source_description})
            WITH ep, ep.uuid AS uuid
            DETACH DELETE ep
            RETURN count(uuid) AS deleted
            """,
            group_id=group_id,
            source_description=source_description,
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
