import asyncio

from wi_data_access.graphiti import get_graph_service
from wi_data_access.pipeline import Step

from ..context import QueryContext
from ..helpers import merge_search_results


class RetrieveByKeyword(Step[QueryContext]):
    async def run(self, ctx: QueryContext) -> None:
        if not ctx.keywords or ctx.structured_result is not None:
            return
        graph = get_graph_service()
        keyword_results = await asyncio.gather(
            *(
                graph.search_by_keyword(
                    user_id=ctx.user_id,
                    keyword=keyword,
                    question=ctx.question,
                    since=ctx.since,
                    until=ctx.until,
                )
                for keyword in ctx.keywords
            )
        )
        ctx.results = merge_search_results(keyword_results)
