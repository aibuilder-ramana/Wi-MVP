"""get_answer as steps, one file each (wi_common.pipeline.Step), run in
ANSWER_PIPELINE's order until one sets ctx.reply. To add a step: a new
stepNN_name.py (or stepNNb_ to slot between two), then one line here.

    step01_already_asked   a second call this turn after questions: stop
    step02_clarify         questions first, before any score
    step03_score           criticality on the complete question
    step04_follow_up       emergency questions after / the plan's weekly check-in
    step05_write_answer    research or the quick answer
    step06_plan_offer      [Make it a plan] [No thanks] after goals; done
"""
from wi_common.pipeline import Step
from wi_super_root.agent.tools.answers.steps.context import AnswerContext
from wi_super_root.agent.tools.answers.steps.step01_already_asked import AlreadyAsked
from wi_super_root.agent.tools.answers.steps.step02_clarify import Clarify
from wi_super_root.agent.tools.answers.steps.step03_score import Score
from wi_super_root.agent.tools.answers.steps.step04_follow_up import FollowUp
from wi_super_root.agent.tools.answers.steps.step05_write_answer import WriteAnswer
from wi_super_root.agent.tools.answers.steps.step06_plan_offer import PlanOffer

ANSWER_PIPELINE: list[Step[AnswerContext]] = [
    AlreadyAsked(),
    Clarify(),
    Score(),
    FollowUp(),
    WriteAnswer(),
    PlanOffer(),
]
