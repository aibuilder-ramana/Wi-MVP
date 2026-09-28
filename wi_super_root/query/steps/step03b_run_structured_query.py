import logging

from wi_data_access.pipeline import Step

from ..context import QueryContext
from ..structured import (
    compute_all_events_result,
    compute_cross_type_result,
    compute_event_attendees_result,
    compute_event_history_result,
    compute_events_result,
    compute_finance_result,
    compute_most_recent_result,
    compute_people_result,
    compute_topics_for_person,
)

logger = logging.getLogger("wi_super_root")


class RunStructuredQuery(Step[QueryContext]):
    """Executes the plan ClassifyStructuredIntent flagged - real code
    (Cypher COUNT DISTINCT / SQL SUM), never an LLM guess. On any failure,
    silently leaves ctx.structured_result unset so the pipeline falls
    through to the normal free-text retrieval/synthesis path exactly as
    if this step didn't exist - this can only add a safer path, never
    remove the existing one.

    Five domains (see prompts.build_classify_structured_intent_prompt for
    why each is separate, not folded into "people"): "people" and
    "topics_for_person" are mirror-image opposites (people-for-topic vs
    topics-for-person) and must never share a handler - collapsing them
    was a real regression found via the full golden-suite run.
    """

    async def run(self, ctx: QueryContext) -> None:
        if not ctx.structured_plan:
            return
        plan = ctx.structured_plan
        domain = plan.get("domain")
        # NOT the same as "the classifier gave no topic" - ctx.keywords
        # comes from a separate, generic free-text keyword-extraction step
        # that runs on every personal question regardless of domain, so it
        # can (and does) return something even when the classifier's own
        # topic_keywords/category were deliberately left empty. Only used
        # as a fallback for domains that need SOME keyword to search by;
        # "events" is handled from the classifier's own two fields
        # directly below, specifically so a real "no topic filter" plan
        # doesn't get quietly overridden by an unrelated generic keyword -
        # confirmed 2026-09: "my upcoming meetings" classified correctly
        # with empty topic_keywords/category, but ctx.keywords' own
        # extraction still returned ["meetings"], which took over here and
        # narrowed a "list everything" plan into a literal substring
        # search that real calendar content ("Meeting: X", singular)
        # doesn't even contain, silently losing every real event.
        plan_topic_keywords = plan.get("topic_keywords") or []
        plan_category = plan.get("category")
        topic_keywords = plan_topic_keywords or ctx.keywords
        category = plan_category
        source = plan.get("source") or "any"
        try:
            if domain == "people" and (topic_keywords or category):
                ctx.structured_result = await compute_people_result(
                    ctx.user_id, topic_keywords, bool(plan.get("intersection")),
                    source=source, category=category,
                )
            elif domain == "most_recent" and (topic_keywords or category):
                ctx.structured_result = await compute_most_recent_result(
                    ctx.user_id, topic_keywords, category, source,
                )
            elif domain == "topics_for_person" and plan.get("person_name"):
                ctx.structured_result = await compute_topics_for_person(
                    ctx.user_id, plan["person_name"], source=source,
                )
            elif domain == "events" and (plan_topic_keywords or plan_category):
                ctx.structured_result = await compute_events_result(
                    ctx.user_id, plan_topic_keywords, plan_category,
                )
            elif domain == "events":
                # Classifier explicitly gave NO topic/category - "what's
                # on my calendar", "any upcoming meetings" - a genuine
                # "list everything" question, not a topic search that
                # happened to match nothing (see compute_all_events_result's
                # own docstring).
                ctx.structured_result = await compute_all_events_result(ctx.user_id)
            elif domain == "event_history" and plan.get("event_title"):
                ctx.structured_result = await compute_event_history_result(
                    ctx.user_id, plan["event_title"],
                )
                # Carries the classifier's read of what the QUESTION asked
                # for (current time vs. reschedule history) alongside the
                # computed facts, so the formatter can answer only that,
                # not everything it happens to know - a plain "when is X"
                # must never mention a superseded time even truthfully in
                # passing, since that answers a question the user didn't
                # ask (found 2026-09, golden-suite grading: doing so reads
                # as the meeting having two valid times and is a fail).
                ctx.structured_result["question_type"] = plan.get("event_question_type") or "current"
            elif domain == "event_attendees" and plan.get("event_title"):
                ctx.structured_result = await compute_event_attendees_result(
                    ctx.user_id, plan["event_title"],
                )
            elif domain == "cross_type" and (topic_keywords or category):
                ctx.structured_result = await compute_cross_type_result(
                    ctx.user_id, topic_keywords, category,
                )
            elif domain == "finance":
                ctx.structured_result = await compute_finance_result(
                    ctx.user_id, plan, ctx.since, ctx.until,
                )
        except Exception:
            logger.exception("RunStructuredQuery failed, falling back to free-text pipeline")
            ctx.structured_result = None
