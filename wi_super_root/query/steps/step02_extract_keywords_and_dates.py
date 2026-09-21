import asyncio

from wi_data_access.pipeline import Step

from ..context import QueryContext
from ..helpers import extract_date_range, extract_relevant_entity_types, extract_topic_keywords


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
        keywords, date_range, entity_types = await asyncio.gather(
            extract_topic_keywords(ctx.question),
            extract_date_range(ctx.question),
            extract_relevant_entity_types(ctx.question),
        )
        ctx.keywords = keywords
        ctx.since, ctx.until = date_range if date_range else (None, None)
        ctx.entity_types = entity_types
