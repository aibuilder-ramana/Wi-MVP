"""The actual "fetch from the knowledge graph, reply" pipeline - channel-
agnostic by design (see _answer_and_reply's docstring), so every inbound
channel (Twilio WhatsApp/SMS in main.py, the direct Meta Graph API webhook
in meta/webhook.py) shares this one implementation and only
supplies its own send_fn. Split out of main.py so a new channel doesn't
have to import FastAPI/Twilio-specific webhook code just to reuse the
answer logic.
"""
import asyncio
import json
import logging
import time
import uuid
from typing import List, Tuple
from urllib.parse import quote

from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import QueryEvent
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.demo import has_connected_google

from .config import get_settings
from .expertise import get_recommendation_addendum
from .expertise.demo_mock import get_mock_answer, get_mock_recommendation_addendum, is_demo_user
from .expertise.llm import complete
from .query import answer_query, get_user_by_phone, google_not_connected_message, not_linked_message
from .wi_social import _safe_social_addendum

logger = logging.getLogger("wi_super_root")

SOMETHING_WENT_WRONG = "Sorry, something went wrong on my end while looking that up. Please try again in a moment."
ACK_MESSAGE = "On it — give me a moment and I'll message you back with the answer."
DEMO_NOT_FOUND_MESSAGE = "I don't have anything on that. Try asking about an upcoming flight, a bill, a meeting, or an appointment."


async def _record_query_event(
    from_number: str, body: str, status: str, duration_ms: int, error_message: str | None,
    user_id=None,
) -> None:
    """Feeds the internal monitoring dashboard (wi_web_service/internal/) -
    the only place a WhatsApp question's outcome and timing get recorded
    anywhere. A failure here is logged, never allowed to block the reply
    itself (see the caller's try/except).
    """
    try:
        async with db_manager.session() as session:
            session.add(QueryEvent(
                user_id=user_id,
                phone_number=from_number,
                question_preview=body[:200],
                status=status,
                duration_ms=duration_ms,
                error_message=error_message[:2000] if error_message else None,
            ))
    except Exception:
        logger.error("failed to record query_event", exc_info=True)


# Every synthetic ExpertisePerson recommended in a "people" addendum
# shares this one real test number rather than its own fake
# ExpertisePerson.phone value (those are already +1555... strings, not
# real numbers - see wi_web_service/circle/serialize.py's _on_wi_ids
# docstring). A real, reachable number here (not a NANPA-reserved 555
# placeholder) is what makes the group-invite flow (meta/webhook.py's
# _send_create_group_prompt) actually testable end to end - every
# synthetic person maps to this one real number, so inviting "them" is a
# real invite a real phone can tap and join.
_DEMO_CONTACT_NUMBER = "16509067224"


def _attach_contact_links(addendum: str, names: List[str], question: str) -> str:
    """Inserts a wa.me link right next to each recommended person's name,
    using the exact name strings from ctx.finalists rather than parsing
    them back out of the LLM's own prose. Direct wa.me/<number>?text=...
    link, not a short redirect through our own domain - a short link and
    a personalized message can't coexist without an extra hop (WhatsApp
    always renders a link's own URL as its visible text), and a hop
    through my.getwi.app before landing on WhatsApp was explicitly
    rejected in favor of one direct link, longer or not.
    """
    for name in names:
        if name not in addendum:
            continue
        prefill = f"Hi {name}, Wi mentioned you might be able to help with: {question}"
        link = f"https://wa.me/{_DEMO_CONTACT_NUMBER}?text={quote(prefill)}"
        addendum = addendum.replace(name, f"{name} ({link})", 1)
    return addendum


# The single shared gate for whether ANY people-recommendation makes
# sense for this question - Circle (real contacts) and Social (new
# people) used to each independently re-ask a near-identical "would
# recommending someone help here" question, with the same hard-exclusion
# rules duplicated in both prompts - wasteful (two LLM calls answering
# almost the same question) and a real risk of the two disagreeing with
# each other on the exact same safety reasoning. Now it's one decision:
# "recommend people at all, yes or no" - if yes, Circle and Social are
# each still free to independently come up empty on their own specific
# merits (Circle might have zero real contacts, Social might find no
# clean stranger-role category), but neither re-litigates whether
# recommending ANYONE was appropriate in the first place.
_SHOULD_RECOMMEND_SYSTEM_PROMPT = """A personal assistant is deciding whether a question would benefit from recommending specific people - either from the user's own network, or new people outside it - rather than just answering the question directly.

Default to YES for any real-world need, decision, or problem - a service, a provider, a purchase, a place to go, a life situation to plan or decide on, a skill/technical problem. Judge by the underlying need, never by the phrasing.

Reply NO only in two cases: (1) the question is purely a lookup of the user's own private data - an email, a bill, an account balance, a specific past transaction, or something already on their calendar - with no one to recommend for it, or (2) it's small talk or trivia with no real-world need behind it at all.

A bare role or place name usually means the user wants to FIND one - YES. That same role paired with an appointment/meeting/booking/schedule word usually means they're checking something already scheduled, not searching for a provider - NO, unless the question also explicitly asks to find/need/look for one.

Reply NO regardless of fit when the question involves: security/credentials specifics (passwords, account access, 2FA, PINs), medical/legal/financial specifics tied to the user's own situation, or an urgent/emergency situation (a safety risk, a crisis, something needing action "right now") - recommending a person is never the right response to these, even when a real-world need is genuinely present.

Your reason must name the actual word(s) in THIS question that drove your decision and state which general rule above applied - never a vague restatement like "this is a lookup" with no words quoted.

Reply with a JSON object: {"decision": "YES" or "NO", "reason": "..."}. Nothing else.
"""


# Strict Structured Outputs (an enum, not a free-text field the model
# could drift on) instead of loose json_object mode - json_object only
# guarantees "this is valid JSON," not that "decision" is ever "YES" or
# "NO" and nothing else; schema-enforced means the API itself rejects
# any other value, no defensive .strip().upper() parsing needed to catch
# a stray "Yes." or "yes" with trailing punctuation.
_SHOULD_RECOMMEND_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "should_recommend_people",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "decision": {"type": "string", "enum": ["YES", "NO"]},
                "reason": {"type": "string"},
            },
            "required": ["decision", "reason"],
            "additionalProperties": False,
        },
    },
}


async def _should_recommend_people(body: str) -> bool:
    """Returns False on any failure, same fail-safe default as a NO
    decision - a people-recommendation is a nice-to-have addition to the
    main answer, never something worth risking a broken reply over.
    """
    try:
        result = await complete(_SHOULD_RECOMMEND_SYSTEM_PROMPT, body, 150, response_format=_SHOULD_RECOMMEND_RESPONSE_FORMAT)
        return json.loads(result)["decision"] == "YES"
    except Exception:
        logger.error("should-recommend-people check failed", exc_info=True, extra={"body_preview": body[:80]})
        return False


async def _demo_recommendation_improvised(user_id, body: str, demo_config) -> Tuple[str, str, list, list]:
    """Registered under "improvised" in _RECOMMENDATION_PIPELINES. No
    expertise data needed - an LLM writes a recommendation on the fly,
    constrained to roster_user_id's ExpertisePerson rows, cached by
    cosine similarity for consistency. Unused while
    DemoConfig.expertise_template_user_id is set (today's production
    config, checked before this registry in _safe_recommendation_addendum
    - see that function's docstring for why it jumps the registry
    entirely).
    """
    if not demo_config.roster_user_id:
        return "", "", [], []
    # Single LLM call, no structured kind tag (see
    # DEMO_MOCK_RECOMMENDATION_SYSTEM_PROMPT rules 3 vs 4) - defaults to
    # "people" since that's the common case for this roster-mode path.
    text = await get_mock_recommendation_addendum(
        body, uuid.UUID(demo_config.roster_user_id), demo_config.cache_similarity_threshold,
    )
    return text, ("people" if text else ""), [], []


async def _demo_recommendation_persisted(user_id, body: str, demo_config) -> Tuple[str, str, list, list]:
    """Registered under "persisted" - runs the real recommendation
    pipeline (expertise/steps) against real Expertise* rows seeded for
    THIS demo user specifically (unlike the expertise_template_user_id
    override, which reads one shared template account for every
    demo-flagged user) - use once a demo account has been seeded with its
    own synthetic expertise dataset.
    """
    return await get_recommendation_addendum(user_id, body)


async def _demo_recommendation_off(user_id, body: str, demo_config) -> Tuple[str, str, list, list]:
    """Registered under "off" (today's FeatureFlags.demo_answer_pipeline
    default fallback for any value this registry doesn't recognize) - no
    addendum for a demo account.
    """
    return "", "", [], []


# Keyed by FeatureFlags.demo_answer_pipeline's value - add a new demo
# recommendation behavior by writing a function with this same
# (user_id, body, demo_config) signature and adding it here, no existing
# entry touched. See that flag's own docstring for why it's a registry
# key rather than a bool.
_RECOMMENDATION_PIPELINES = {
    "improvised": _demo_recommendation_improvised,
    "persisted": _demo_recommendation_persisted,
    "off": _demo_recommendation_off,
}


async def _safe_recommendation_addendum(user_id, body: str) -> Tuple[str, str, list, list]:
    """Wraps the real/demo recommendation pipelines so a bug on this
    (separate, newer) side can never break the main answer - the two
    pipelines run in parallel via asyncio.gather below, and this is what
    keeps a failure here from propagating into that gather and taking the
    real answer down with it.

    Returns (text, kind, names, finalists) - kind is "people" or
    "external_fallback" (see expertise/context.py's addendum_kind), "" when
    text is "" - so the caller (_answer_and_reply) can word a real network
    match differently from a suggested outside platform, instead of calling
    both "people who might help." names is the exact finalist names behind
    a "people" addendum, letting the caller attach a contact link per
    person without re-parsing the LLM's prose. finalists is the raw
    ctx.finalists list behind a "people" addendum (see
    expertise/__init__.py's docstring) - for a caller building something
    structured per-person, e.g. a WhatsApp carousel card. Both names and
    finalists are always [] for every demo pipeline below, none of which
    have a structured finalist list, only name/topic strings.

    A demo account (see config.DemoConfig) gets its people-recommendation
    from expertise_template_user_id when that's configured - the real
    classify/resolve/retrieve/rerank pipeline (expertise/steps), run
    against the one account that actually has a real Expertise* dataset,
    shared read-only across every demo-flagged account the same way
    wi_web_service/circle/demo.py shares it for Circle Intelligence. This
    check runs BEFORE _RECOMMENDATION_PIPELINES, deliberately independent
    of FeatureFlags.demo_answer_pipeline: the main answer can be an LLM
    mock while "who to ask" still reflects the real network, never a
    weaker fake roster just because the main answer is simulated. The
    registry only runs once no template account is configured. A real,
    non-demo account is completely unaffected either way.
    """
    try:
        if not get_data_access_settings().feature_flags.circle_recommendations_enabled:
            return "", "", [], []
        if not await is_demo_user(user_id):
            return await get_recommendation_addendum(user_id, body)
        demo_config = get_settings().demo
        if demo_config.expertise_template_user_id:
            return await get_recommendation_addendum(
                uuid.UUID(demo_config.expertise_template_user_id), body,
            )
        pipeline = _RECOMMENDATION_PIPELINES.get(
            get_data_access_settings().feature_flags.demo_answer_pipeline, _demo_recommendation_off,
        )
        return await pipeline(user_id, body, demo_config)
    except Exception:
        logger.error("recommendation pipeline failed", exc_info=True, extra={"body_preview": body[:80]})
        return "", "", [], []


async def _demo_answer_improvised(user_id, body: str, demo_config) -> Tuple[str, bool]:
    """Registered under "improvised" in _ANSWER_PIPELINES. The answer
    never reads this account's graph at all, only
    expertise/demo_mock.py's small fixed fact set - a genuine miss
    (get_mock_answer returns None) still needs a real reply sent back,
    unlike an addendum which can just be omitted, so this falls back to
    an honest "I don't have that" instead of silence.
    """
    mock_answer = await get_mock_answer(body, demo_config.cache_similarity_threshold)
    return (mock_answer if mock_answer is not None else DEMO_NOT_FOUND_MESSAGE), True


async def _demo_answer_persisted(user_id, body: str, demo_config) -> Tuple[str, bool]:
    """Registered under "persisted" - the main answer still reads this
    demo account's own real graph (same as a real account), only the
    separate recommendation addendum differs in this mode. Kept as its
    own registry entry rather than reusing "off"'s function so a future
    mode-specific change to persisted's main answer has somewhere to go
    without touching "off".
    """
    return await answer_query(user_id, body), False


async def _demo_answer_off(user_id, body: str, demo_config) -> Tuple[str, bool]:
    """Registered under "off" (and the fallback for any value this
    registry doesn't recognize) - a demo account's main answer is the
    real graph answer, identical to a real account's.
    """
    return await answer_query(user_id, body), False


# Keyed by FeatureFlags.demo_answer_pipeline's value - add a new demo
# answer behavior by writing a function with this same
# (user_id, body, demo_config) signature and adding it here, no existing
# entry touched.
_ANSWER_PIPELINES = {
    "improvised": _demo_answer_improvised,
    "persisted": _demo_answer_persisted,
    "off": _demo_answer_off,
}


async def _answer_or_mock(user_id, body: str) -> Tuple[str, bool]:
    """Chooses the MAIN answer's own source. A real (non-demo) account
    always gets the real graph answer; a demo account's answer is picked
    from _ANSWER_PIPELINES by FeatureFlags.demo_answer_pipeline.

    Returns (answer, used_improvised_mock) - the second lets
    _answer_and_reply drop a same-turn external-fallback suggestion (see
    below), since the improvised mock already claims to fully answer a
    find-a-service question with invented specific options (per
    DEMO_MOCK_ANSWER_SYSTEM_PROMPT rule 1) - suggesting an outside platform
    right after that contradicts an answer that already named someone. A
    real network match doesn't have this problem, since it's genuinely new
    information the mock couldn't have had.
    """
    if not await is_demo_user(user_id):
        return await answer_query(user_id, body), False
    demo_config = get_settings().demo
    pipeline = _ANSWER_PIPELINES.get(
        get_data_access_settings().feature_flags.demo_answer_pipeline, _demo_answer_off,
    )
    return await pipeline(user_id, body, demo_config)


# Upper bound on how many separate WhatsApp messages one answer gets
# split into - enough to feel like it's arriving progressively rather
# than as one wall of text, without turning into a string of separate
# notification pings for the user.
_MAX_ANSWER_CHUNKS = 3
_CHUNK_SEND_DELAY_SECONDS = 1.0


def _split_into_chunks(text: str, max_chunks: int) -> List[str]:
    """Splits on paragraph boundaries (blank lines) first - the LLM's own
    answer already uses these to separate distinct points, so this is
    the one boundary guaranteed to make sense to split on without
    re-parsing sentence structure. A short, single-paragraph answer (a
    system message like SOMETHING_WENT_WRONG or not_linked_message())
    naturally stays one chunk - nothing special-cases those, this just
    has nothing to split. If there are more paragraphs than max_chunks,
    merges from the end backward until within budget - overflow always
    merges into a later chunk, never drops content.
    """
    paragraphs = [p for p in text.split("\n\n") if p.strip()]
    if not paragraphs:
        return [text] if text else []
    while len(paragraphs) > max_chunks:
        paragraphs[-2] = paragraphs[-2] + "\n\n" + paragraphs[-1]
        paragraphs.pop()
    return paragraphs


async def _send_chunked(send_fn, from_number: str, text: str, confirm_fn=None) -> None:
    """Sends text as up to _MAX_ANSWER_CHUNKS separate messages instead of
    one wall of text - see _split_into_chunks for the boundary/overflow
    rules. WhatsApp has no real progressive-reveal/streaming capability
    (confirmed: a sent message can't be edited in place), so this is the
    closest approximation - several complete messages arriving close
    together, not true token streaming.

    confirm_fn is optional (None for Twilio/SMS, which has no delivery-
    status webhook wired up here) - when given (meta/webhook.py's
    _wait_for_delivery), each chunk's send is confirmed delivered before
    the next one goes out, same reasoning as the carousel functions: a
    fixed delay between same-type messages is lower-risk than the
    fast-message-overtakes-slow-carousel case, but not risk-free, and
    ordering matters enough here to use the real confirmation where it's
    available rather than just hoping a delay is long enough.
    """
    if not get_data_access_settings().feature_flags.chunked_delivery_enabled:
        await asyncio.to_thread(send_fn, from_number, text)
        return
    chunks = _split_into_chunks(text, _MAX_ANSWER_CHUNKS)
    for chunk in chunks:
        wamid = await asyncio.to_thread(send_fn, from_number, chunk)
        if confirm_fn is not None:
            await confirm_fn(wamid)
        else:
            await asyncio.sleep(_CHUNK_SEND_DELAY_SECONDS)


async def _answer_and_reply(
    from_number: str, body: str, send_fn,
    send_carousel_fn=None, send_social_carousel_fn=None, confirm_delivery_fn=None,
) -> None:
    """Runs after the webhook has already returned to its caller - a real
    graph+LLM answer (the LLM call goes through a relay to a paired
    desktop's local model) routinely takes well past a synchronous webhook
    window (observed: 30s-2min+ for a single answer, against a window
    commonly cited around 15s), so the only way to reliably deliver an
    answer at all is to ack the webhook immediately and send the real
    reply as its own outbound message once it's ready.

    send_fn is send_whatsapp_message, send_sms_message, or (direct Meta
    Graph API path) meta.sender.send_text_message - the answer
    pipeline itself (lookup, the two gathered pipelines, the addendum
    wording) is identical across all of them; only the outbound delivery
    differs, so the webhook that received the inbound message picks which
    one to pass in rather than this function knowing about channels at all.

    send_carousel_fn/send_social_carousel_fn are optional (None for
    Twilio/SMS, which has no carousel capability here) - Circle (real
    contacts) and Social (mock/generated strangers outside the network)
    are independent recommendation pipelines, not an either/or routing
    decision: gated by ONE shared yes/no check (_should_recommend_people -
    "does this question warrant recommending anyone at all"), and if that
    says yes, both are tried, each free to independently come up empty on
    its own specific merits. A single question can produce both, one, or
    neither, rendered as two separately-labeled carousels when both
    apply, never blended into one list. Both are genuinely async now (not
    just plain callables run via asyncio.to_thread) - the Meta
    implementations wait for each other's real delivery confirmation
    internally before anything that must follow them goes out (see
    meta/webhook.py's _send_and_confirm/_wait_for_delivery),
    which is why they're awaited directly here rather than thread-wrapped.

    confirm_delivery_fn is optional (None for Twilio/SMS) - passed through
    to _send_chunked so the main answer's own chunks wait for real
    delivery confirmation between each one too, on channels where that's
    available.
    """
    start = time.monotonic()
    user_id = None
    status = "SUCCESS"
    error_message = None
    carousel_finalists = None
    social_candidates = None
    try:
        user = await get_user_by_phone(from_number)
        if user is None:
            status = "NOT_LINKED"
            answer = not_linked_message()
        elif not await has_connected_google(user.id):
            # A real account (phone IS linked), just hasn't connected
            # Google yet - distinct from NOT_LINKED above. Without this
            # check, this fell through to the real answer pipeline
            # against an empty graph, giving a generic "I don't have
            # that" instead of telling the user what to actually do.
            user_id = user.id
            status = "GOOGLE_NOT_CONNECTED"
            answer = google_not_connected_message()
        else:
            user_id = user.id
            # Three fully separate pipelines, run together: the existing
            # answer pipeline, Circle's real-network recommendation, and
            # Social's stranger recommendation - see expertise/__init__.py
            # and wi_social.py. Both recommendation sides are wrapped so a
            # bug in either can never affect the main answer or each
            # other.
            (answer, used_mock), should_recommend = await asyncio.gather(
                _answer_or_mock(user.id, body),
                _should_recommend_people(body),
            )
            if should_recommend:
                (
                    (addendum, addendum_kind, addendum_names, addendum_finalists),
                    (social_category, social_candidates_result),
                ) = await asyncio.gather(
                    _safe_recommendation_addendum(user.id, body),
                    _safe_social_addendum(body),
                )
            else:
                # The shared gate already said no - don't even attempt
                # either sub-pipeline (each of which would otherwise run
                # its own further real work: Circle's topic resolution/
                # candidate retrieval/evidence fetch, Social's category
                # inference) just to have it come back empty anyway.
                addendum, addendum_kind, addendum_names, addendum_finalists = "", "", [], []
                social_category, social_candidates_result = None, []
            if social_category and send_social_carousel_fn is not None:
                social_candidates = social_candidates_result
            if used_mock and addendum_kind == "external_fallback":
                # The improvised mock already claims to fully answer a
                # find-a-service question with invented specific options
                # (see _answer_or_mock) - suggesting an outside platform
                # right after that contradicts it, and has nothing left to
                # usefully add once the mock has already "found" something.
                # A real network match doesn't have this problem.
                addendum = ""
            if addendum:
                if addendum_kind == "people":
                    # The Carousel API requires a minimum of 2 cards (see
                    # meta.sender.send_carousel_message) - a
                    # single recommended person falls back to the
                    # existing text+link behavior below instead of
                    # attempting (and failing) a 1-card carousel send.
                    if send_carousel_fn is not None and len(addendum_finalists) >= 2:
                        carousel_finalists = addendum_finalists
                    else:
                        # A bare "\n\n" join reads as two separately-
                        # generated messages stapled together - a bold
                        # section header reliably signals "this next part
                        # is different content," turning it into one
                        # cohesive answer.
                        addendum = _attach_contact_links(addendum, addendum_names, body)
                        answer = f"{answer}\n\n*People who might help:*\n{addendum}"
                else:
                    # An external-fallback suggestion isn't "people who
                    # might help" - it reads as a natural part of the main
                    # answer instead, no header needed.
                    answer = f"{answer}\n\n{addendum}"
    except Exception as error:
        status = "FAILED"
        error_message = f"{type(error).__name__}: {error}"
        logger.error(
            "whatsapp query failed", exc_info=True,
            extra={"from_number": from_number, "body_preview": body[:80]},
        )
        answer = SOMETHING_WENT_WRONG

    duration_ms = int((time.monotonic() - start) * 1000)
    await _record_query_event(from_number, body, status, duration_ms, error_message, user_id)
    await _send_chunked(send_fn, from_number, answer, confirm_fn=confirm_delivery_fn)
    # Circle before Social, and each one is fully awaited (including its
    # own internal delivery-confirmation waits) before the next starts -
    # no explicit delay needed between them, since the await itself
    # already guarantees the first carousel (and its own Create Group
    # Chat follow-up) is confirmed delivered before the second begins.
    if carousel_finalists:
        await send_carousel_fn(from_number, carousel_finalists, body)
    if social_candidates:
        await send_social_carousel_fn(from_number, social_candidates, body)
