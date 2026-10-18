import asyncio

from wi_data_access.graphiti import get_graph_service
from wi_data_access.pipeline import Step

from ..context import QueryContext
from ..helpers import expand_keywords_with_aliases, merge_search_results


class RetrieveByKeyword(Step[QueryContext]):
    async def run(self, ctx: QueryContext) -> None:
        if not ctx.keywords:
            return
        graph = get_graph_service()
        # Widens the search to any other real topic name confirmed to be
        # the same subject (see expand_keywords_with_aliases) - retrieval
        # only, so "Lisbon offsite" also finds episodes filed under
        # "Team Offsite" for the same real trip; the answer below still
        # comes entirely from synthesizing the real content this finds,
        # never from the alias table itself.
        search_keywords = await expand_keywords_with_aliases(ctx.user_id, ctx.keywords)
        keyword_results = await asyncio.gather(
            *(
                graph.search_by_keyword(
                    user_id=ctx.user_id,
                    keyword=keyword,
                    question=ctx.question,
                    since=ctx.since,
                    until=ctx.until,
                )
                for keyword in search_keywords
            )
        )
        ctx.results = merge_search_results(keyword_results)
