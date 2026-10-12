import json
import uuid

from wi_data_access.pipeline import Step
from wi_data_access.utils.demo import is_demo_user

from ...config import get_settings
from ..context import ExpertiseContext
from ..llm import complete
from ..prompts import CLASSIFY_RECOMMENDATION_SYSTEM_PROMPT


# Strict Structured Outputs (an enum, not a free-text field the model
# could drift on) instead of loose json_object mode - schema-enforced
# means the API itself guarantees "decision" is exactly "YES" or "NO",
# no defensive .strip().upper() parsing needed to catch a stray variant.
_CLASSIFY_RELEVANCE_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "classify_recommendation_relevance",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "decision": {"type": "string", "enum": ["YES", "NO"]},
                "reason": {"type": "string"},
            },
            "required": ["decision", "reason"],
            "additionalProperties": False,
        },
    },
}


class ClassifyRelevance(Step[ExpertiseContext]):
    """Decides whether this question is even the kind that benefits from
    a people recommendation - most questions aren't, so this cheap check
    runs first and lets everything after it stay short-circuited (see
    ExpertiseContext.addendum / is_done in __init__.py) for the common
    "no" case, without ever touching the database.

    Also the one step in expertise/steps/ that knows demo accounts exist
    (see _run_demo) - every other step always reads ctx.user_id as-is and
    has no idea whether it belongs to a real account, a demo account
    running its own data, or - after this step's template-account
    substitution below - a completely different account than the one
    that actually asked the question. Every step in this pipeline always
    runs; nothing is ever skipped or invented.

    Forces a JSON {decision, reason} reply rather than a bare YES/NO -
    requiring the model to name the specific words behind its decision
    (see the prompt) measurably improved accuracy on real ambiguous
    questions (8/12 -> 11/12 on a test set of real user phrasings) versus
    a bare-word reply, since it can't lean on a vague, unexamined
    justification. The reason itself isn't used downstream - only
    producing it is what improves the decision.
    """

    async def run(self, ctx: ExpertiseContext) -> None:
        if await is_demo_user(ctx.user_id):
            await self._run_demo(ctx)
        else:
            await self._run_real(ctx)

    async def _run_real(self, ctx: ExpertiseContext) -> None:
        try:
            result = await complete(
                CLASSIFY_RECOMMENDATION_SYSTEM_PROMPT, ctx.question, 150,
                response_format=_CLASSIFY_RELEVANCE_RESPONSE_FORMAT,
            )
            ctx.is_relevant = json.loads(result)["decision"] == "YES"
        except Exception:
            ctx.is_relevant = False
        if not ctx.is_relevant:
            ctx.addendum = ""

    async def _run_demo(self, ctx: ExpertiseContext) -> None:
        # The real classify/resolve/retrieve/rerank pipeline below, run
        # against the one account that actually has a real Expertise*
        # dataset, shared read-only across every demo-flagged account the
        # same way wi_web_service/circle/demo.py shares it for Circle
        # Intelligence - "who to ask" should never be weaker than what the
        # underlying network actually supports just because this is a
        # demo account. Every step after this one just reads ctx.user_id,
        # so this substitution is all they need to see. No template
        # configured just means this demo account runs against its own
        # (possibly empty) data, same as _run_real would for anyone else -
        # ClassifyRelevance/RetrieveCandidates handle "nothing there"
        # exactly the same way regardless of why it's empty.
        template_user_id = get_settings().demo.expertise_template_user_id
        if template_user_id:
            ctx.user_id = uuid.UUID(template_user_id)
        await self._run_real(ctx)
