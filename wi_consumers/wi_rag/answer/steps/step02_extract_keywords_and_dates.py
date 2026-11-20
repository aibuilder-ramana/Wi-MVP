import asyncio

from wi_common.pipeline import Step

from ..context import QueryContext
from ..helpers import (
    extract_comparison_periods,
    extract_date_range,
    extract_relevant_entity_types,
    extract_topic_keywords,
)


class ExtractKeywordsAndDates(Step[QueryContext]):
    """Only PERSONAL_QUESTION gets keyword/date extraction - WRITE_ACTION
    and UNCLEAR already stopped the pipeline in ClassifyIntent, and
    GENERAL_QUESTION has no graph-relevant keywords to extract, so it
    keeps the defaults (empty keywords, no date range) and falls through
    later steps naturally (RetrieveByKeyword no-ops on empty keywords).
    """

    async def run(self, ctx: QueryContext) -> None:
        if ctx.intent != "PERSONAL_QUESTION":
            return
        keywords, date_range, comparison, entity_types = await asyncio.gather(
            extract_topic_keywords(ctx.question, user_id=ctx.user_id),
            extract_date_range(ctx.question, user_id=ctx.user_id),
            extract_comparison_periods(ctx.question, user_id=ctx.user_id),
            extract_relevant_entity_types(ctx.question, user_id=ctx.user_id),
        )
        ctx.keywords = keywords
        ctx.entity_types = entity_types

        if comparison:
            # since/until become the UNION of both periods, so every
            # existing retrieval path (which only knows one range) still
            # correctly covers both - SynthesizeAnswer is what actually
            # tells the two periods apart, using each fact's own (date:)
            # annotation against the real boundaries stored here.
            ctx.comparison_periods = list(comparison)
            (_, start_a, end_a), (_, start_b, end_b) = comparison
            ctx.since = min(start_a, start_b)
            ctx.until = max(end_a, end_b)
        else:
            ctx.since, ctx.until = date_range if date_range else (None, None)
