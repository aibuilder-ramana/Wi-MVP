from wi_data_access.graphiti import get_graph_service
from wi_data_access.pipeline import Step

from ..context import QueryContext


class RetrieveByDateRange(Step[QueryContext]):
    """Runs when the question names a real date range but no keyword search
    found anything usable - either no keywords were extracted at all (a
    broad "how much did I spend between X and Y" naming no merchant), or
    keyword search came back empty. Without this step such a question fell
    straight to RetrieveFallbackRankedSearch, which has no date awareness
    at all (a pure semantic-similarity ranking over the WHOLE graph,
    regardless of date) - confirmed live, it returned the same 2 of 4 real
    in-range transactions no matter how much more data was ingested, since
    ranking, not date, decided what won the top-N slots. This step scopes
    by date first at the Cypher level instead, the same precision
    RetrieveByKeyword already gets for a named keyword.
    """

    async def run(self, ctx: QueryContext) -> None:
        if ctx.structured_result is not None:
            return
        if ctx.since is None and ctx.until is None:
            return
        if ctx.results is not None and (ctx.results.edges or ctx.results.nodes):
            return
        graph = get_graph_service()
        ctx.results = await graph.search_by_date_range(
            user_id=ctx.user_id, question=ctx.question, since=ctx.since, until=ctx.until,
        )
