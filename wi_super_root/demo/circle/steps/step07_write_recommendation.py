import json
import logging

from llm_gateway.usage import Feature, LLMUsage
from wi_common.pipeline import Step
from wi_super_root.demo.circle.context import ExpertiseContext
from wi_super_root.demo.circle.llm import complete
from wi_super_root.demo.circle.prompts import WRITE_RECOMMENDATION_SYSTEM_PROMPT

logger = logging.getLogger("wi_super_root.circle.write_recommendation")

# Strict JSON-schema response_format (see query/helpers.py's
# _STRUCTURED_ANSWER_RESPONSE_FORMAT for the same pattern elsewhere in this
# codebase) - structured {name, reason} pairs instead of a pre-formatted
# numbered-list string, so a caller wanting per-person data (e.g. a
# WhatsApp carousel card, see meta/webhook.py) doesn't have to
# re-parse prose the LLM already free-formed once. The text addendum
# (ctx.addendum) is still built below, just assembled from this structured
# data rather than trusted to come back pre-formatted.
_RECOMMENDATION_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "people_recommendations",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "people": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "reason": {"type": "string"},
                        },
                        "required": ["name", "reason"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["people"],
            "additionalProperties": False,
        },
    },
}


class WriteRecommendation(Step[ExpertiseContext]):
    """The only step that writes prose - and only from the structured
    context pack, never raw candidate data (see step06). Always the last
    step: whatever it produces (including "" on an empty/failed result)
    becomes the pipeline's final result.
    """

    async def run(self, ctx: ExpertiseContext) -> None:
        try:
            result = await complete(
                WRITE_RECOMMENDATION_SYSTEM_PROMPT, json.dumps(ctx.context_pack), 500,
                _RECOMMENDATION_RESPONSE_FORMAT,
                usage=LLMUsage(Feature.CIRCLE_SEARCH, ctx.user_id),
            )
            people = json.loads(result).get("people", [])
        except Exception:
            logger.warning("writing the recommendation failed; none added", exc_info=True)
            ctx.addendum = ""
            return

        if not people:
            ctx.addendum = ""
            return

        # WhatsApp bold via single asterisks - same numbered "1. *Name* -
        # reason." shape the text addendum has always had, just assembled
        # from structured data now instead of trusted to come back
        # pre-formatted from the LLM.
        ctx.addendum = "\n".join(f"{i}. *{p['name']}* - {p['reason']}" for i, p in enumerate(people, start=1))
        ctx.addendum_kind = "people"
        ctx.card_blurbs = {p["name"]: p["reason"] for p in people}
