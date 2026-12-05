"""Clarification first, before any score (clarify/in_answer.py): whether to
ask doesn't depend on how important the bare question looks. Missing
details -> the questions, once, with a [Just suggest] button; otherwise what
to assume (and whether it may be an emergency) goes into the details. A
simple fact asks nothing; a plan the user asked for is never held up."""
import logging

from langchain_core.messages import HumanMessage

from wi_common.pipeline import Step
from wi_super_root.agent.tools.answers import plan
from wi_super_root.agent.tools.answers.clarify import in_answer
from wi_super_root.agent.tools.answers.steps.context import AnswerContext
from wi_super_root.agent.tools.approvals import open_items
from wi_super_root.agent.tools.approvals.pending import CLARIFY_KIND, JUST_SUGGEST_ANSWER
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.tools.get_answer")


class Clarify(Step[AnswerContext]):
    async def run(self, ctx: AnswerContext) -> None:
        if not in_answer.enabled_for(ctx.from_number):
            return
        ctx.check = check = await in_answer.check(ctx.question, ctx.details, ctx.state, user_id=ctx.user_id)
        if check is None:
            return
        if check.ask and _just_answered(ctx):
            # They answered (or tapped Just suggest on) these questions: never ask again, assume the rest.
            ctx.check = check = in_answer.answered(check)
        if check.ask and not ctx.make_plan:
            text = check.questions_message()
            logger.info("get_answer", extra={"route": "clarify", "topic": check.topic})
            button: dict[str, str] = dict(plan.JUST_SUGGEST)
            if get_settings().agent.open_items_enabled:
                ref = await open_items.open_item(ctx.user_id, CLARIFY_KIND, {
                    "topic": check.topic, "question": text, "request": _latest_words(ctx)[:300]})
                tap = open_items.button(ref, JUST_SUGGEST_ANSWER, "Just suggest")
                button = {"id": tap["id"], "title": tap["title"]}
            ctx.reply = (text, {"kind": in_answer.CLARIFY_ARTIFACT_KIND, "text": text, "topic": check.topic,
                                "buttons": [button]})
            return
        ctx.urgent = check.urgent
        if note := check.details_note():
            ctx.details = f"{note} {ctx.details}".strip()


def _latest_human(ctx: AnswerContext) -> str:
    for message in reversed(ctx.state.get("messages") or []):
        if isinstance(message, HumanMessage):
            return str(message.content)
    return ""


def _just_answered(ctx: AnswerContext) -> bool:
    """The message answers an open clarifying-questions item (graph.py put
    that note in front of it)."""
    latest = _latest_human(ctx)
    return latest.startswith(open_items.ANSWERED_PREFIX) and "clarifying questions" in latest.split("]", 1)[0]


def _latest_words(ctx: AnswerContext) -> str:
    from wi_super_root.agent.memory.chat import window as memory_context  # noqa: PLC0415 - only here

    return memory_context.user_text(_latest_human(ctx))
