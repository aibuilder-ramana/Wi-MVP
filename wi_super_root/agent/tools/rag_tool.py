"""Thinnest possible wrapper around the existing, heavily-tuned answer_query
pipeline (wi_answer_query - 8+ steps, many "confirmed live" bug fixes).
One call in, one string out - deliberately NOT decomposed into finer-
grained agent-visible steps, which would reintroduce exactly the LLM-
routing fragility that pipeline was built to avoid.

skip_intent_classification=True: the agent's own tool-calling (real
OpenAI/Anthropic function-calling) already decided this needs the
personal knowledge base by choosing to call this tool at all - that IS
the intent understanding now, done once, by the model that's actually
reasoning about the whole conversation. Re-running answer_query's
separate 4-bucket WRITE_ACTION/PERSONAL_QUESTION/GENERAL_QUESTION/
UNCLEAR classifier on top would be redundant, and its UNCLEAR path could
even override what the agent already correctly decided (a real personal
question the classifier happens to misfire on). wi_demo (no agent, no
tool-level intent decision of its own) still goes through the full
classifier - it has nothing else to decide intent with.
"""
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from wi_answer_query import answer_query


@tool
async def ask_personal_knowledge_base(question: str, config: RunnableConfig) -> str:
    """Answer a question using the user's personal knowledge graph - email
    and calendar history already ingested. Use for ANY question about
    the CONTENT/subject-matter of the user's own data - what happened,
    who said what, past transactions/orders/appointments, which emails
    are about a given topic (e.g. "job applications I've gotten
    recently") - this is true even when the question says "recently" or
    "lately"; those words describe a time window, not a request to list
    the raw inbox, and this tool already knows what's recent. Only use
    the live calendar/email tools instead when the request has NO
    subject-matter at all - just "show me what's in my inbox/calendar"
    with nothing to look for. Do NOT use this for anything requiring a
    live web search.
    """
    user_id = config["configurable"]["user_id"]
    return await answer_query(user_id, question, skip_intent_classification=True)
