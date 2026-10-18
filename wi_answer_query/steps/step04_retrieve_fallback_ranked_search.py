from wi_data_access.graphiti import get_graph_service
from wi_data_access.pipeline import Step

from ..config import get_settings
from ..context import QueryContext
from ..helpers import merge_search_results


class RetrieveFallbackRankedSearch(Step[QueryContext]):
    """Always runs a date-blind, semantic-similarity-ranked search over the
    whole graph and merges it into whatever RetrieveByKeyword/RetrieveByDateRange
    already found, rather than only running when that prior step found
    nothing - a non-empty keyword result is not the same thing as a
    relevant one. Confirmed live (real Gmail data, 2026-10): the question
    "What job applications ... and which companies were they from?"
    extracted the keyword "companies" alongside "job applications" and
    "recruiter outreach"; the literal substring match on "companies" hit
    hundreds of unrelated AGM/e-voting/corporate-governance emails (which
    all mention "Companies Act"), while the real job-application emails
    (e.g. "Application Acknowledgement for Job - SDE II at Navi") never
    matched any extracted keyword at all. That non-empty-but-irrelevant
    result used to skip this step entirely under the old "only run if
    empty" guard, so the one search that actually ranks by meaning instead
    of literal substrings never got a chance to surface the real answer.
    Merging (not replacing) means a strong keyword match still contributes
    its facts even when this broader search also finds something.

    Does NOT run when the question named an explicit time window
    (ctx.since/until set) and RetrieveByDateRange already made a real,
    date-scoped attempt - this step's search is date-BLIND (ranks by
    semantic similarity over the whole graph, regardless of when anything
    happened). Found live 2026-09: "what happened with my emails this
    week" - zero real episodes in that actual week - still got a
    confident, specific-sounding answer citing real people/topics from
    unrelated dates, because an empty-but-real SearchResults (0
    edges/nodes) looked identical to "never tried" to the old guard here.
    Overriding a real date constraint with date-blind content isn't a
    reasonable fallback, it's answering a different question than the one
    asked - that risk is unchanged by now also merging on the non-empty
    path, so the date-window skip stays exactly as strict as before.
    """

    async def run(self, ctx: QueryContext) -> None:
        if ctx.since is not None or ctx.until is not None:
            return
        graph = get_graph_service()
        num_results = get_settings().query.max_facts_in_reply

        fallback_results = None
        if ctx.entity_types:
            filtered = await graph.search(
                user_id=ctx.user_id, query=ctx.question, num_results=num_results,
                node_labels=ctx.entity_types,
            )
            if filtered.edges or filtered.nodes:
                fallback_results = filtered

        if fallback_results is None:
            fallback_results = await graph.search(
                user_id=ctx.user_id, query=ctx.question, num_results=num_results
            )

        ctx.results = (
            fallback_results
            if ctx.results is None
            else merge_search_results([ctx.results, fallback_results])
        )
