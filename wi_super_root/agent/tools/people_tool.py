"""One combined tool wrapping both Circle (the user's real network) and
Social (mock candidates outside it) - not two separate tools.
answer_pipeline.py's _should_recommend_people already treats these as a
single yes/no decision with both run together and merged; splitting them
into two agent-visible tools would make the orchestrator re-derive "call
Circle, Social, or both" itself, strictly worse than the one judgment
call already tuned for this. Safe to let the central LLM decide *whether*
to call this tool at all (unlike the write tools) since it's additive/
non-destructive - worst case is an unhelpful suggestion appended.
"""
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from wi_people_recommendation.circle import get_recommendation_addendum
from wi_people_recommendation.social import _safe_social_addendum


@tool
async def recommend_people(question: str, config: RunnableConfig) -> str:
    """Find people who could help with this - from the user's own network
    (people they already know) or, if nobody in their network fits, people
    outside it. Use when the question is about finding/needing a person,
    service, or expertise - not for a private-data lookup about the user's
    own past (use the personal knowledge base tool for that).
    """
    user_id = config["configurable"]["user_id"]
    addendum, _kind, _names, _finalists = await get_recommendation_addendum(user_id, question)
    category, candidates = await _safe_social_addendum(question)

    parts = []
    if addendum:
        parts.append(addendum)
    if category and candidates:
        lines = [f"- {c['name']} ({c['category']}, {c['location_label']}): {c['bio']}" for c in candidates]
        parts.append(f"Outside your network, for {category}:\n" + "\n".join(lines))
    return "\n\n".join(parts) if parts else "No relevant people found."
