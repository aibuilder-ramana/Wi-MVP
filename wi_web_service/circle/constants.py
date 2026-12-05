"""Fixed vocab for Circle Intelligence: how the real `relationship.type`
values the synthetic dataset already writes (see
wi_consumers/wi_rag/wi_rag_testing/expertise_demo_data/source_data and ExpertisePerson.relationship) map onto
the 6 circles the UI groups people into, plus the reranking weights.
"""
from typing import Any

# ExpertisePerson.relationship["type"] -> circle bucket key. Real
# distribution (checked directly against production, 2026-09-26, for the
# only account with expertise data): community_contact 282, friend 283,
# former_colleague 286, professional_contact 284, family 273, neighbor 276,
# colleague 316 - every person already has a `type`, so unlike the original
# mockup this dataset has no genuine "not sorted yet" bucket; that bucket
# and its "help sort" onboarding queue are dropped rather than faked.
CIRCLE_FOR_RELATIONSHIP_TYPE = {
    "family": "family",
    "friend": "friends",
    "colleague": "work",
    "former_colleague": "work",
    "professional_contact": "work",
    "neighbor": "hood",
    "community_contact": "community",
}

CIRCLE_META = {
    "family": {"label": "Family", "color": "#b8572f", "tint": "#f7e6dd"},
    "friends": {"label": "Friends", "color": "#5b3ea8", "tint": "#ece7f7"},
    "work": {"label": "Work", "color": "#1d4f9c", "tint": "#e3ebf7"},
    "hood": {"label": "Neighborhood", "color": "#1f7a5a", "tint": "#e0f0e9"},
    "community": {"label": "Community", "color": "#8a5a00", "tint": "#fbefd9"},
    # Distinct from every circle above: not a real group, just "Wi hasn't
    # placed this person yet" - relationship["type"] missing or unrecognized
    # AND no circle_override set. Today's only account has every person
    # already typed, so this never fires yet, but a freshly-imported
    # contact list (no conversations seen yet) will land here instead of
    # being silently guessed into "community".
    "unsorted": {"label": "Not sorted yet", "color": "#6b7681", "tint": "#f1f2f1"},
}
CIRCLE_ORDER = ["family", "friends", "work", "hood", "community", "unsorted"]

RELATIONSHIP_TYPE_LABEL = {
    "family": "Family member",
    "friend": "Friend",
    "colleague": "Colleague",
    "former_colleague": "Former colleague",
    "professional_contact": "Professional contact",
    "neighbor": "Neighbor",
    "community_contact": "Community contact",
}


def circle_for_person(relationship: dict[str, Any], circle_override: str | None) -> str:
    if circle_override in CIRCLE_META:
        return circle_override
    return CIRCLE_FOR_RELATIONSHIP_TYPE.get(relationship.get("type") or "", "unsorted")


# expertise_kind (ExpertisePersonTopicScore.expertise_kind) display labels -
# real data has 3 values, not the 2 the original mockup invented.
EXPERTISE_KIND_LABEL = {
    "durable": "Professional",
    "situational": "Went through it",
    "mixed": "Both",
}

# Deterministic phrase per ExpertiseClaim.predicate, used to build a plain,
# evidence-grounded sentence instead of an LLM-phrased one - the same
# "deterministic formatter over LLM for bounded structured facts" rule
# already applied elsewhere in this codebase (wi_super_root/query/helpers.py's
# _format_events_answer and friends), extended here because templating one
# claim per person per topic at UI-render scale is exactly the bounded,
# short, structured case that calls for it rather than a per-row LLM call.
PREDICATE_PHRASE = {
    "recently_experienced": "recently experienced",
    "has_expertise": "has expertise in",
    "has_experience": "has experience with",
    "attended": "attended",
    "planning": "is planning",
    "recommended": "recommended",
}

# Reranking weights - deliberately identical to
# wi_super_root/expertise/steps/step04_rerank_candidates.py's constants
# (same design-doc formula), duplicated only because wi_web_service cannot
# import that package. Keep these two files in sync if the formula changes.
W_TOPIC_RELEVANCE = 0.30
W_EXPERTISE_SCORE = 0.23
W_CONFIDENCE = 0.12
W_RELATIONSHIP_STRENGTH = 0.11
W_REACHABILITY = 0.07
W_RECENCY = 0.07
W_SOURCE_DIVERSITY = 0.05
MULTI_TOPIC_BONUS = 0.05
MULTI_TOPIC_BONUS_CAP = 0.15

MIN_CONFIDENCE = 0.55
CANDIDATE_LIMIT = 200
