"""See /docs/ARCHITECTURE.md for design rationale."""
import asyncio
import logging
import re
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
from neo4j import AsyncGraphDatabase

from wi_common.config import get_settings
from . import dedup_patches  # noqa: F401 - applies patch at import time, see module docstring
from . import edge_invalidation_patches  # noqa: F401 - applies patch at import time, see module docstring
from . import status_history_patches  # noqa: F401 - applies patch at import time, see module docstring
from . import topic_backfill
from .embedder_adapter import GatewaySDKEmbedder
from .llm_adapter import GatewaySDKLLMClient
from .ontology import CUSTOM_EXTRACTION_INSTRUCTIONS, EDGE_TYPE_MAP, EDGE_TYPES, ENTITY_TYPES
from .reranker import GatewayRerankerClient

logger = logging.getLogger(__name__)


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


# Conservative char cap for text sent to embedding - the embedding model's
# real limit is 8192 *tokens*, but episode content (raw email bodies) can
# contain long runs of non-English text/HTML entities that tokenize far
# denser than the ~4 chars/token English average, and a single oversized
# passage fails the whole batched embeddings call, not just itself.
_EMBEDDING_MAX_CHARS = 6000


def _truncate_for_embedding(text: str) -> str:
    return text[:_EMBEDDING_MAX_CHARS]


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def group_id_for_user(user_id: uuid.UUID | str) -> str:
    return f"user-{user_id}"


# Matches wi_super_root/query/structured/events.py's own _START_TIME_RE
# exactly - every calendar episode's content includes this line verbatim
# (see wi_connectors/processors/calendar.py: f"Start: {start_time}").
# Duplicated rather than imported since wi_super_root is a separate
# service with no shared import path for this.
_START_TIME_RE = re.compile(r"^Start:\s*(.+)$", re.MULTILINE)


def _normalize_start_time(raw: str) -> str:
    try:
        return datetime.fromisoformat(raw.strip()).isoformat()
    except ValueError:
        return raw.strip()


class GraphService:
    def __init__(self):
        settings = get_settings()

        driver = Neo4jDriver(
            uri=settings.neo4j.uri,
            user=settings.neo4j.user,
            password=settings.neo4j.password,
            database=settings.neo4j.database,
        )
        # graphiti_core's Neo4jDriver.__init__ hardcodes its underlying
        # neo4j client with no way to pass extra connection-pool config
        # through (uri/user/password/database only) - that client's
        # liveness_check_timeout defaults to None, meaning a pooled
        # connection is handed back out for reuse with NO health probe no
        # matter how long it sat idle. If the server silently dropped it
        # in the meantime (an Aura-side restart/hiccup, observed live and
        # repeatedly, 2026-10: the exact same "defunct connection"/
        # SessionExpired failure recurring across unrelated runs over an
        # hour+), that reuse only discovers the connection is dead mid-read,
        # burning through retries before surfacing as a hard failure.
        # Rebuilt here (not via Neo4jDriver's constructor, which has no
        # hook for this) with a real liveness check: anything idle more
        # than 30s gets a cheap health probe before reuse, so a connection
        # that died while idle gets transparently replaced instead of
        # handed back out and failing on first real use. Safe to replace
        # immediately after construction - the driver client above never
        # opens an actual connection until first use, so nothing is
        # discarded mid-use here.
        driver.client = AsyncGraphDatabase.driver(
            uri=settings.neo4j.uri,
            auth=(settings.neo4j.user or "", settings.neo4j.password or ""),
            liveness_check_timeout=30,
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
        connector_type: Optional[str] = None,
    ) -> AddEpisodeResults:
        group_id = group_id_for_user(user_id)
        result = await _retry_on_rate_limit(lambda: self._graphiti.add_episode(
            name=name,
            episode_body=episode_body,
            source_description=source_description,
            reference_time=reference_time,
            source=source,
            group_id=group_id,
            entity_types=ENTITY_TYPES,
            edge_types=EDGE_TYPES,
            edge_type_map=EDGE_TYPE_MAP,
            custom_extraction_instructions=CUSTOM_EXTRACTION_INSTRUCTIONS,
            # graphiti-core 0.30.2's incremental community update
            # (`communities, community_edges = await semaphore_gather(...)`
            # in graphiti_core/graphiti.py) unpacks a list with one result
            # per extracted entity into exactly 2 variables - it only works
            # by coincidence when an episode extracts exactly 2 entities,
            # and raises ValueError("too many values to unpack") for any
            # other count. Off until that's fixed upstream; the periodic
            # full build_communities() rebuild (see sync/scheduler.py)
            # is already this app's source of truth for communities anyway.
            update_communities=False,
        ))
        # Confirmed live (scale test, 2026-09): the main extraction call above
        # reliably misses Topic entities for purely transactional text (a
        # class registration confirmation with no explicit "hobby" language),
        # even with custom_extraction_instructions targeting this exact case -
        # see topic_backfill.py's own docstring. Never overrides a Topic the
        # main call did find; a no-op in that case.
        try:
            await topic_backfill.ensure_topic_captured(
                self._graphiti, result.episode, result.nodes, group_id
            )
        except Exception:
            logger.warning("topic_backfill.ensure_topic_captured failed", exc_info=True)
        if connector_type:
            # Set directly from the ingestion pipeline's own known
            # connector_type, never LLM-inferred - the same "code, not a
            # guess" reasoning as topic_backfill.py, and the pipeline
            # already knows this deterministically at call time. Stored as
            # a list, not overwritten, since one entity can legitimately be
            # seen across multiple sources over time (e.g. a Person
            # mentioned in both Gmail and Calendar) - the point (see
            # "more data, not less") is to accumulate that, not replace it.
            try:
                await self._graphiti.driver.execute_query(
                    """
                    UNWIND $uuids AS node_uuid
                    MATCH (n:Entity {uuid: node_uuid, group_id: $group_id})
                    SET n.source = CASE
                        WHEN n.source IS NULL THEN [$connector_type]
                        WHEN NOT $connector_type IN n.source THEN n.source + $connector_type
                        ELSE n.source
                    END
                    """,
                    uuids=[node.uuid for node in result.nodes],
                    group_id=group_id,
                    connector_type=connector_type,
                )
            except Exception:
                logger.warning("setting entity source failed", exc_info=True)
        return result

    async def build_communities(self, group_ids: Optional[List[str]] = None) -> Dict[str, int]:
        """Full community rebuild. Nothing calls this on a schedule any
        more (wi_connectors has no cron); update_communities=True on add_episode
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

    async def search_by_date_range(
        self,
        user_id: uuid.UUID,
        question: str,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
    ) -> SearchResults:
        """Same shape as search_by_keyword, minus the keyword requirement -
        for a question that names a real date range but no specific
        merchant/topic/person (e.g. "how much did I spend between July 1
        and August 3", no bank named). Confirmed live (real-data test,
        2026-09): with no keyword to search on, such a question fell to
        RetrieveFallbackRankedSearch, which has no date awareness
        whatsoever (a pure semantic-similarity ranking over the whole
        graph, any date) - it returned the same 2 of 4 real in-range
        transactions regardless of how much more data was ingested,
        because ranking, not date, decided what won the top-N slots. This
        method scopes by date FIRST at the Cypher level, the same
        precision search_by_keyword already gets, just without also
        requiring a keyword match.

        Requires at least one of since/until - an unbounded call would
        return the entire graph, which is exactly the "no floor to reject
        anything" failure search_by_keyword's own precision work was
        built to avoid.
        """
        if since is None and until is None:
            return SearchResults(edges=[], nodes=[])

        group_id = group_id_for_user(user_id)
        date_clauses = []
        params: Dict[str, Any] = {
            "group_id": group_id,
            "limit": get_settings().graphiti.keyword_search_episode_limit,
        }
        if since is not None:
            date_clauses.append("ep.valid_at >= $since")
            params["since"] = since
        if until is not None:
            date_clauses.append("ep.valid_at < $until")
            params["until"] = until
        date_filter = " AND ".join(date_clauses)

        episode_records, _, _ = await self._graphiti.driver.execute_query(
            f"""
            MATCH (ep:Episodic {{group_id: $group_id}})
            WHERE {date_filter}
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

        edge_passages = [_truncate_for_embedding(edge.fact) for edge in edges]
        node_passages = [_truncate_for_embedding(f"{node.name}: {node.summary}") for node in nodes]
        episode_passages = [
            _truncate_for_embedding(f"{episode.name}: {episode.content}") for episode in episodes
        ]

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

    async def purge_gmail_episode_content(self, cutoff: datetime, batch_size: int = 500) -> int:
        """Blanks the email text and subject of every Gmail episode ingested
        before `cutoff`, across all users. The episode node and the facts
        and entities extracted from it stay, so answers keep working from
        those; only the copy of the email itself goes. Returns how many
        episodes were purged."""
        purged = 0
        while True:
            records, _, _ = await self._graphiti.driver.execute_query(
                """
                MATCH (ep:Episodic)
                WHERE toLower(ep.source_description) STARTS WITH 'gmail'
                  AND ep.created_at < $cutoff
                  AND ep.content_purged_at IS NULL
                WITH ep LIMIT $batch_size
                SET ep.content = '', ep.name = 'Email', ep.content_purged_at = datetime()
                RETURN count(ep) AS purged
                """,
                cutoff=cutoff,
                batch_size=batch_size,
            )
            count = records[0]["purged"] if records else 0
            purged += count
            if count < batch_size:
                return purged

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

    async def known_topic_categories(self, user_id: uuid.UUID) -> List[str]:
        """Every distinct Topic.category value this user's graph currently
        has - used by wi_rag.topics to constrain its per-item topic
        extraction to categories that already exist, rather than letting
        an LLM invent new ones per item.
        """
        group_id = group_id_for_user(user_id)
        records, _, _ = await self._graphiti.driver.execute_query(
            "MATCH (t:Entity {group_id: $group_id}) WHERE 'Topic' IN labels(t) AND t.category IS NOT NULL "
            "RETURN DISTINCT t.category AS category",
            group_id=group_id,
        )
        return sorted({r["category"] for r in records if r["category"]})

    async def close(self) -> None:
        await self._graphiti.close()


graph_service = GraphService()


def get_graph_service() -> GraphService:
    return graph_service
