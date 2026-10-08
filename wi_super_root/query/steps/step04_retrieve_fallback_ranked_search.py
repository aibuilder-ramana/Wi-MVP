from wi_data_access.graphiti import get_graph_service
from wi_data_access.pipeline import Step

from ...config import get_settings
from ..context import QueryContext


class RetrieveFallbackRankedSearch(Step[QueryContext]):
    """Runs whenever keyword retrieval found nothing usable - either no
    keywords were extracted at all, or the keyword search came back with
    no facts/entities (episodes alone don't count - see GraphService.
    _filter_by_relevance for why episodes and facts/entities are filtered
    differently).

    Does NOT run when the question named an explicit time window
    (ctx.since/until set) and RetrieveByDateRange already made a real,
    date-scoped attempt that came back empty - that is a genuine "nothing
    in this window," not "nobody has looked yet," and this step's search
    is date-BLIND (ranks by semantic similarity over the whole graph,
    regardless of when anything happened). Found live 2026-09: "what
    happened with my emails this week" - zero real episodes in that
    actual week - still got a confident, specific-sounding answer citing
    real people/topics from unrelated dates, because an empty-but-real
    SearchResults (0 edges/nodes) looked identical to "never tried" to
    the guard below. Overriding a real date constraint with date-blind
    content isn't a reasonable fallback, it's answering a different
    question than the one asked.
    """

    async def run(self, ctx: QueryContext) -> None:
        if ctx.structured_result is not None:
            return
        if ctx.results is not None and (ctx.results.edges or ctx.results.nodes):
            return
        if ctx.since is not None or ctx.until is not None:
            return
        graph = get_graph_service()
        num_results = get_settings().query.max_facts_in_reply

        if ctx.entity_types:
            filtered = await graph.search(
                user_id=ctx.user_id, query=ctx.question, num_results=num_results,
                node_labels=ctx.entity_types,
            )
            if filtered.edges or filtered.nodes:
                ctx.results = filtered
                return

        ctx.results = await graph.search(
            user_id=ctx.user_id, query=ctx.question, num_results=num_results
        )
