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
    """

    async def run(self, ctx: QueryContext) -> None:
        if ctx.structured_result is not None:
            return
        if ctx.results is not None and (ctx.results.edges or ctx.results.nodes):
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
