"""Clarification first, before any score (clarify/clarify_question.py): whether to
ask doesn't depend on how important the bare question looks. Missing
details -> the questions, once, with a [Just suggest] button (one question
with likely answers: the first two as buttons too); otherwise what
to assume (and whether it may be an emergency) goes into the details. A
simple fact asks nothing; a plan the user asked for is never held up."""
import logging

from langchain_core.messages import HumanMessage

from wi_common.pipeline import Step
from wi_super_root.agent.answers import plan
from wi_super_root.agent.answers.steps.context import AnswerContext
from wi_super_root.agent.clarify import answers_store
from wi_super_root.agent.clarify import question as clarify_question
from wi_super_root.agent.waiting import open_items
from wi_super_root.agent.waiting.store import CLARIFY_KIND, JUST_SUGGEST_ANSWER
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.tools.get_answer")
OPTION_BUTTONS = 2          # WhatsApp allows 3 buttons: two likely answers and [Just suggest]


class Clarify(Step[AnswerContext]):
    async def run(self, ctx: AnswerContext) -> None:
        if not clarify_question.enabled_for(ctx.from_number):
            return
        ctx.check = check = await clarify_question.check(ctx.question, ctx.details, ctx.state, user_id=ctx.user_id)
        if check is None:
            return
        if check.ask and ctx.answered:
            # They answered (or tapped Just suggest on) these questions: never ask again, assume the rest.
            ctx.check = check = clarify_question.answered(check)
        # Their reply answers Wi's questions: the question is the one those questions were
        # about plus their answers, from the conversation, not from what the agent passed.
        answering_clarification = check.asked_before or ctx.answered
        if answering_clarification and not check.ask:
            await answers_store.record(ctx.user_id, check, _latest_words(ctx))
        if answering_clarification and (
                asked := clarify_question.previous_request(ctx.state.get("messages") or [])):
            ctx.question = clarify_question.complete_question(asked[0], asked[1], _latest_words(ctx), ctx.question)
        # Answers to Wi's questions keep the deterministic original + questions
        # + exact reply assembled above. The model's standalone rewrite is useful
        # only for new questions and ordinary follow-ups.
        if check.canonical_question and not answering_clarification:
            ctx.question = check.canonical_question
        if check.ask and not ctx.make_plan:
            text = check.questions_message()
            logger.info("get_answer", extra={"route": "clarify", "topic": check.topic})
            button: dict[str, str] = dict(plan.JUST_SUGGEST)
            options: list[str] = []
            buttons: list[dict[str, str]] = [button]
            if get_settings().agent.open_items_enabled:
                single = check.ask[0] if len(check.ask) == 1 else None
                options = list(single.options[:OPTION_BUTTONS]) if single else []
                ref = await open_items.open_item(ctx.user_id, CLARIFY_KIND, {
                    "topic": check.topic, "question": text, "request": _latest_words(ctx)[:300],
                    # The question these questions are about, so the answer is rebuilt from it on any
                    # channel or chat - never from a rewrite of the reply (live 2026-12-20, web: "What
                    # should my child major in?" was answered as a hobby).
                    "original": ctx.question[:1500],
                    "ask": single.ask if single else "", "options": options})
                tap = open_items.button(ref, JUST_SUGGEST_ANSWER, "Just suggest")
                buttons = [*({"id": b["id"], "title": b["title"]} for b in open_items.option_buttons(ref, options)),
                           {"id": tap["id"], "title": tap["title"]}]
            ctx.reply = (text, {"kind": clarify_question.CLARIFY_ARTIFACT_KIND, "text": text, "topic": check.topic,
                                "buttons": buttons, "question": ctx.question[:1500]})
            return
        ctx.urgent = check.urgent
        if note := check.details_note():
            ctx.details = f"{note} {ctx.details}".strip()


def _latest_human(ctx: AnswerContext) -> str:
    for message in reversed(ctx.state.get("messages") or []):
        if isinstance(message, HumanMessage):
            return str(message.content)
    return ""


def _latest_words(ctx: AnswerContext) -> str:
    from wi_super_root.agent.memory.chat import window as memory_context  # noqa: PLC0415 - only here

    return memory_context.user_text(_latest_human(ctx))
