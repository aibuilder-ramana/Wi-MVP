"""Score the complete question (what they asked plus their answers) once with
wi-criticality (criticality/gate.py): at or above RESEARCH_THRESHOLD ->
research and the Wi Expert card, together - one line for both (owner,
2026-12-29). A plan the user asked for and a possible
emergency are always researched. The cards after the answer follow this one
decision (gate.decided) - no second score."""
import logging

from wi_common.pipeline import Step
from wi_super_root.agent.answers.criticality import gate as criticality_gate
from wi_super_root.agent.answers.steps.context import AnswerContext

logger = logging.getLogger("wi_super_root.agent.tools.get_answer")


class Score(Step[AnswerContext]):
    async def run(self, ctx: AnswerContext) -> None:
        ctx.verdict = verdict = await criticality_gate.classify_turn(ctx.question, str(ctx.state.get("about_user") or ""))
        ctx.deep = criticality_gate.goes_deep(verdict) or ctx.make_plan or ctx.urgent
        # Research, the Circle cards and the expert card all follow `deep`.
        criticality_gate.decided(ctx.deep, ctx.question)
        logger.info("get_answer", extra={
            "route": "research" if ctx.deep else "quick",
            "expert": ctx.deep,
            "score": verdict.score if verdict else None,
            "status": verdict.status if verdict else "not_scored",
            "make_plan": ctx.make_plan,
        })
