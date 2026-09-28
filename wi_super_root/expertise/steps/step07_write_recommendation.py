import json

from wi_data_access.pipeline import Step

from ..context import ExpertiseContext
from ..llm import complete
from ..prompts import WRITE_RECOMMENDATION_SYSTEM_PROMPT


class WriteRecommendation(Step[ExpertiseContext]):
    """The only step that writes prose - and only from the structured
    context pack, never raw candidate data (see step06). Always the last
    step: whatever it produces (including "" on NONE/failure) becomes
    the pipeline's final result.
    """

    async def run(self, ctx: ExpertiseContext) -> None:
        try:
            result = await complete(
                WRITE_RECOMMENDATION_SYSTEM_PROMPT, json.dumps(ctx.context_pack), 500,
            )
        except Exception:
            ctx.addendum = ""
            return

        result = result.strip()
        if result.upper() == "NONE":
            ctx.addendum = ""
        else:
            ctx.addendum = result
            ctx.addendum_kind = "people"
