"""Wi Social - the "find me nearby X" pipeline, entirely separate from Wi
Circle (./circle/, your own ExpertisePerson network). Circle answers "who
I already know can help with this"; Social answers "introduce me to a real
Wi user I don't know yet, filtered by category and location."

Mock data only for now, by explicit choice - there's no real cross-user
category/location data model yet (every registered User would need a
self-reported or inferred category + location field, neither of which
exists today). SOCIAL_PROFILES stands in for that future real pool.

classify_social_query is a narrow LLM call (structured output, fast
model), never a hardcoded "find me nearby" regex. It doesn't decide
WHETHER to recommend a stranger - get_social_result() always calls it
and relies on it to self-gate (see that function) - only its own
picking-the-best-fitting-role judgment, always committing to one rather
than giving up, same "never show nobody" guarantee Circle's own
synthetic-match fallback already has.

Moved here from wi_people_recommendation/social (2026-10, that package
was deleted) - demo-only now; the real agent's recommend_people tool
was removed rather than pointed at mock data.
"""
import asyncio
import json
import logging
from typing import Optional, TypedDict

from llm_gateway.clients import build_client
from wi_data_access.config import get_settings as get_data_access_settings

from .config import get_settings
from .recommendation import RecommendationResult

logger = logging.getLogger("wi_demo.social")


class SocialProfile(TypedDict):
    name: str
    age: int
    gender: str
    location_label: str
    category: str
    tags: list[str]
    bio: str


SOCIAL_PROFILES: list[SocialProfile] = [
    {
        "name": "Ram Patel",
        "age": 32,
        "gender": "Man",
        "location_label": "Mission District, SF",
        "category": "hiking",
        "tags": ["Day hikes", "Camping", "Photography"],
        "bio": "Just moved to the area and wants a regular weekend hiking crew. Usually up for 8 to 12 mile trails around Marin and the coast.",
    },
    {
        "name": "Priya Nair",
        "age": 29,
        "gender": "Woman",
        "location_label": "Bernal Heights, SF",
        "category": "soccer",
        "tags": ["Pickup games", "5-a-side", "Weekend leagues"],
        "bio": "Plays pickup soccer most Saturday mornings and is looking for more people to fill out the roster.",
    },
    {
        "name": "David Chen",
        "age": 41,
        "gender": "Man",
        "location_label": "Oakland, CA",
        "category": "insurance agent",
        "tags": ["Auto", "Home", "Licensed in CA"],
        "bio": "A licensed insurance agent in the East Bay, usually works with home and auto policies for people new to the area.",
    },
    {
        "name": "Maya Rodriguez",
        "age": 35,
        "gender": "Woman",
        "location_label": "Noe Valley, SF",
        "category": "running",
        "tags": ["Trail running", "Half marathons", "Early mornings"],
        "bio": "Trains for half marathons and runs the Glen Park trails most mornings before work - always happy for company.",
    },
    {
        "name": "Jordan Lee",
        "age": 38,
        "gender": "Man",
        "location_label": "Berkeley, CA",
        "category": "insurance agent",
        "tags": ["Life", "Health", "Licensed in CA"],
        "bio": "Focuses on life and health insurance, and volunteers a lot of time explaining options to people who've never shopped for it before.",
    },
    {
        "name": "Sofia Alvarez",
        "age": 27,
        "gender": "Woman",
        "location_label": "Mission District, SF",
        "category": "soccer",
        "tags": ["5-a-side", "Beginners welcome"],
        "bio": "Organizes a casual 5-a-side game every other Sunday and is always looking for a couple more players.",
    },
]


def _fast_client():
    cfg = get_settings().llm
    return build_client(cfg.provider, cfg.fast_model or cfg.model, cfg.api_key, cfg.base_url)


_CLASSIFY_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "social_query_classification",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "applicable": {"type": "boolean"},
                "category": {"type": "string"},
            },
            "required": ["applicable", "category"],
            "additionalProperties": False,
        },
    },
}

# This IS the relevance gate - there is no separate upstream check
# (the "answer_pipeline.py shared _should_recommend_people gate" this
# used to defer to was removed at some point; this prompt's old text
# still assumed it existed). Confirmed live (2026-11-02): a plain
# "hello" was getting "always commit to one plausible category"'d into
# a fabricated stranger recommendation and shown as a real carousel -
# get_social_result's own docstring already claimed this function
# self-gates on relevance ("classify_social_query returning None means
# 'doesn't apply'"), so this prompt now actually does that job instead
# of just asserting it already happened.
_CLASSIFY_SYSTEM_PROMPT = """Decide whether this message genuinely calls for introducing the user to a stranger who could help - a real, specific need (a task, problem, plan, or goal), not small talk, a greeting, an acknowledgment, a vague or empty message, or a question already answerable from the user's own world (ask about their own contacts/data, general knowledge, etc.).

If it does NOT call for a stranger recommendation: {"applicable": false, "category": ""}.

If it DOES: pick the single best-fitting stranger person-role - a human's profession, hobby, or role (e.g. "insurance agent", "running buddy", "divorce lawyer", "real estate agent") - someone outside the user's own contacts who'd genuinely help with the underlying need. Judge the underlying need, not just the literal phrasing: "my lease is ending soon" -> "real estate agent"; "I'm trying to get back into shape" -> "running buddy".

The category itself must be a PERSON-ROLE NOUN, never a VENUE, PROGRAM, BUSINESS, or PRODUCT - these name the THING being looked for, not a person to meet. "looking for kids classes" -> "kids' activity instructor" (the person who runs them), not "kids classes" itself; "any good yoga studios nearby" -> "yoga instructor", not "yoga studio".

Reply with a JSON object: {"applicable": true/false, "category": "..."}. Nothing else.
"""


async def classify_social_query(question: str) -> Optional[str]:
    """Returns the best-fitting stranger person-role category for this
    question, or None if it doesn't call for a stranger recommendation at
    all (greetings, small talk, vague/empty messages, anything already
    answerable from the user's own world) - this IS the relevance gate,
    see _CLASSIFY_SYSTEM_PROMPT's own comment for why. None also covers
    an actual failure (the LLM call itself breaking) - same safe default
    either way, nothing to recommend.
    """
    try:
        client = _fast_client()
        result = await asyncio.to_thread(
            client.complete, _CLASSIFY_SYSTEM_PROMPT, question, 60, _CLASSIFY_RESPONSE_FORMAT, 0.0,
        )
        parsed = json.loads(result)
    except Exception:
        logger.error("social query classification failed", exc_info=True, extra={"question": question[:80]})
        return None

    if not parsed.get("applicable"):
        return None
    return parsed.get("category") or None


_MAX_CANDIDATES = 5


def find_social_candidates(category: str, limit: int = _MAX_CANDIDATES) -> list[SocialProfile]:
    """Case-insensitive substring match against the mock pool's own
    category/tags - not the kind of freeform-text field extraction the
    "never regex" rule is about (see classify_social_query above, which IS
    the LLM call that rule requires); this just filters an already-clean,
    already-short category string against a small fixed mock list. Returns
    every match up to limit (e.g. both "soccer" profiles), not just the
    first - the caller shows up to 5 as a carousel instead of one card.
    """
    category_lower = category.lower()
    matches = []
    for profile in SOCIAL_PROFILES:
        haystack = profile["category"].lower() + " " + " ".join(t.lower() for t in profile["tags"])
        if category_lower in haystack or any(word in haystack for word in category_lower.split()):
            matches.append(profile)
            if len(matches) >= limit:
                break
    return matches


_GENERATE_PROFILE_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "generated_social_profile",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "age": {"type": "integer"},
                "gender": {"type": "string"},
                "location_label": {"type": "string"},
                "bio": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["name", "age", "gender", "location_label", "bio", "tags"],
            "additionalProperties": False,
        },
    },
}

_GENERATE_PROFILE_SYSTEM_PROMPT = """Invent one plausible, ordinary person who fits the given category - a first+last name, a realistic adult age, a gender, a Bay Area-sounding neighborhood or city as location_label (e.g. "Noe Valley, SF", "Berkeley, CA"), 2-3 short tags related to the category, and one short, natural-sounding bio sentence explaining why they fit it (written the way a real person's bio would read, not a job posting). Keep it grounded and ordinary, never exaggerated, and never a real, identifiable person.

If the input includes a "Gender:" line, the invented person must have exactly that gender (and a name that matches it) - this is the caller keeping the overall candidate list mixed, not a stylistic suggestion.

The bio is shown to someone who hasn't been told this person's name yet (name stays hidden until they mutually accept an introduction) - write it entirely in third person without ever using the name, e.g. "Plays pickup soccer most Saturday mornings..." not "Priya plays pickup soccer...". Still return the name in its own field.
"""


async def generate_social_candidate(category: str, gender: Optional[str] = None) -> SocialProfile:
    """Called whenever find_social_candidates doesn't fill the full
    candidate list on its own - there must always be a recommendation,
    never a "nobody found" dead end (same reasoning Circle's
    GenerateSyntheticMatch step already applies when the real network has
    no match - see ../circle/steps/step04c_generate_synthetic_match.py).
    The generated profile is kept in SOCIAL_PROFILES afterward so the
    same category finds it directly next time instead of generating a
    different person for an identical ask - mirrors how a synthetic
    Circle match gets written into the real ExpertisePerson tables so the
    network "remembers" it.

    gender is an optional steer (e.g. "Man"/"Woman"), used by
    _classify_and_route to keep the final candidate list mixed rather
    than skewing all one way - the 6-profile mock pool itself is small
    enough that a category's real matches are often all one gender (e.g.
    both "insurance agent" profiles are men), so without this the padding
    generation would just as easily reinforce that skew as correct it.
    """
    client = _fast_client()
    user_prompt = f"Category: {category}"
    if gender:
        user_prompt += f"\nGender: {gender}"
    result = await asyncio.to_thread(
        client.complete, _GENERATE_PROFILE_SYSTEM_PROMPT, user_prompt, 200,
        _GENERATE_PROFILE_RESPONSE_FORMAT, 0.9,
    )
    data = json.loads(result)
    profile: SocialProfile = {
        "name": data["name"],
        "age": data["age"],
        "gender": data["gender"],
        "location_label": data["location_label"],
        "category": category,
        "tags": data["tags"],
        "bio": data["bio"],
    }
    SOCIAL_PROFILES.append(profile)
    # "name" (not "candidate_name") would collide with LogRecord's own
    # reserved attribute and raise KeyError inside the logging call
    # itself - observed live: this crashed the entire background task
    # silently (no error message back to the user, no card, just the
    # earlier ack and then nothing) since the exception came from
    # logger.info, after the profile was already generated and appended.
    logger.info("generated social candidate", extra={"category": category, "candidate_name": profile["name"]})
    return profile


# Matches Circle's own upper bound (../circle/steps/step04_rerank_
# candidates.py's _FINALIST_COUNT) - a full set every time a Social
# recommendation fires at all, never a partial one.
_TARGET_SOCIAL_CANDIDATES = 3


async def get_social_result(question: str) -> RecommendationResult:
    """Wraps classify_social_query + find_social_candidates/generate_
    social_candidate so a bug here can never affect the main answer or
    Circle's own recommendation, AND self-gates on relevance -
    classify_social_query returning None means "doesn't apply", not a
    failure. This is the one function wi_demo/pipeline.py calls for
    Social; the predefined RecommendationResult.addendum shape (plain
    text, "" when nothing to add) is what every caller can rely on
    staying fixed even if everything below this point gets rewritten.

    candidates always reaches exactly _TARGET_SOCIAL_CANDIDATES once a
    category is found - padded via generate_social_candidate the same
    gender-balanced way each time, each padding candidate targeting
    whichever gender is currently behind in the running list, so a
    category whose real mock matches are all one gender (e.g. both
    "insurance agent" profiles are men) still ends up a real mix rather
    than reinforcing that skew.
    """
    try:
        if not get_data_access_settings().feature_flags.social_recommendations_enabled:
            return RecommendationResult()
        category = await classify_social_query(question)
        if not category:
            return RecommendationResult()
        candidates = find_social_candidates(category)
        while len(candidates) < _TARGET_SOCIAL_CANDIDATES:
            men = sum(1 for c in candidates if c["gender"].strip().lower() == "man")
            women = len(candidates) - men
            next_gender = "Man" if men <= women else "Woman"
            candidates.append(await generate_social_candidate(category, gender=next_gender))
        lines = [f"- {c['name']} ({c['category']}, {c['location_label']}): {c['bio']}" for c in candidates]
        addendum = f"Outside your network, for {category}:\n" + "\n".join(lines)
        return RecommendationResult(addendum=addendum, kind="social", candidates=candidates)
    except Exception:
        logger.error("wi social addendum failed", exc_info=True, extra={"question_preview": question[:80]})
        return RecommendationResult()
