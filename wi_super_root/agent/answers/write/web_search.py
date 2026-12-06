"""The quick web answer: a plain function, called by the agent's get_answer
tool (agent/tools/answers/get_answer_tool.py) when the question's
criticality score is below RESEARCH_THRESHOLD, or there is no score.

It uses the search-capable model (answer_from_general_knowledge in wi_rag).
The question alone loses what makes an answer fit this user - asked for
bachelor party destinations, the search model listed Miami and Vegas for a
user in India, dated December 2023. So it also sends today's date in the
user's own time zone, and `about_user`: their time zone, what Wi knows about
them, the details the agent passed, and their last few messages (their
words only - never Wi's replies or tool results, which hold email and
calendar content).
"""
import uuid

from wi_rag.answer.helpers import answer_from_general_knowledge
from wi_super_root.agent.answers.write.research import today


async def quick_answer(question: str, *, user_id: uuid.UUID, tz_name: str | None, about_user: str) -> str:
    return str(await answer_from_general_knowledge(
        question, user_id=user_id, today=today(tz_name), about_user=about_user,
    ))
