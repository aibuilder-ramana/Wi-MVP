"""Low-level helpers - one LLM/graph call each, no pipeline awareness.
Steps (see steps/) call these; the steps are what know the order and the
short-circuiting.
"""
import asyncio
import json
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta, timezone
from typing import List, Optional, Tuple

from graphiti_core.search.search_config import SearchResults
from sqlalchemy import select

from llm_gateway.clients import LLMClient, build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import TopicAlias
from wi_common.db.session import db_manager
from wi_common.utils.whatsapp_style import WHATSAPP_STYLE
from wi_rag.graph.ontology import ENTITY_TYPES

from .config import QueryConfig, get_settings
from .prompts import (
    CLASSIFY_SYSTEM_PROMPT,
    EXTRACT_TOPIC_SYSTEM_PROMPT,
    GENERAL_KNOWLEDGE_SYSTEM_PROMPT,
    NOT_FOUND_SENTINEL,
    build_extract_comparison_periods_prompt,
    build_extract_date_range_prompt,
    build_extract_entity_types_prompt,
    build_synthesize_prompt,
)

logger = logging.getLogger("wi_super_root")


def _default_client(usage: LLMUsage) -> LLMClient:
    cfg = get_settings().llm
    return build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=usage)


def _fast_client(usage: LLMUsage) -> LLMClient:
    cfg = get_settings().llm
    return build_client(cfg.provider, cfg.fast_model or cfg.model, cfg.api_key, cfg.base_url, usage=usage)


def _search_client(usage: LLMUsage) -> LLMClient:
    """Only for answer_from_general_knowledge - see LLMConfig.search_model's
    docstring for why this is a model swap, not a provider swap.
    """
    cfg = get_settings().llm
    return build_client(cfg.provider, cfg.search_model or cfg.model, cfg.api_key, cfg.base_url, usage=usage)


NOT_FOUND_MESSAGE = (
    "I don't have any information about that yet. Try asking again once "
    "your Gmail/Calendar have synced, or ask something else."
)

UNCLEAR_MESSAGE = "I don't understand the question."

WRITE_ACTION_MESSAGE = "I don't support write actions as of now."


async def classify_message(text: str, *, user_id: uuid.UUID) -> str:
    try:
        client = _fast_client(LLMUsage(Feature.RAG_ANSWER, user_id))
        query_settings = get_settings().query
        result = await asyncio.to_thread(
            client.complete,
            CLASSIFY_SYSTEM_PROMPT,
            text,
            query_settings.classify_max_tokens,
            temperature=query_settings.llm_temperature,
        )
        label = result.strip().upper()
        if label in ("WRITE_ACTION", "PERSONAL_QUESTION", "GENERAL_QUESTION", "UNCLEAR"):
            return label
    except Exception:
        # Silently defaulting to PERSONAL_QUESTION used to hide exactly
        # this: a control-plane failure here (the same flakiness that can
        # also make synthesize_grounded_answer fail) meant a plainly
        # generic question like "give me info about world war 2" got
        # defaulted into the personal-data retrieval path instead of
        # GeneralKnowledgeFallback, with no trace of why in the logs.
        logger.exception("classify_message failed, defaulting to PERSONAL_QUESTION")
    return "PERSONAL_QUESTION"


# Catches a capitalized proper noun (an acronym like "HDFC"/"SBI", or a
# mixed-case brand like "Netflix"/"Zomato") the model missed - live tracing
# (2026-09) found a terse phrasing like "HDFC spends" or "Zomato spends"
# gets the model to say NONE even though the name is right there, because
# the whole fragment reads as a broad question with nothing grammatically
# marked as a name. An ALL-CAPS-only version of this check caught "HDFC"
# but missed "Zomato" (mixed case) with the exact same phrasing - this
# broader version catches both. Excludes common sentence-starters so it
# doesn't fire on ordinary capitalized-because-it's-first-word words like
# "What"/"How"/"Did". Cheap and deterministic (no extra LLM call), and can
# only ever add a keyword, never remove one - matching "extract more, not
# less": a wrong extra keyword just returns an empty graph search, but a
# missed real one loses the answer outright.
_CAPITALIZED_WORD_RE = re.compile(r"\b[A-Za-z]{2,}\b")
_SENTENCE_STARTER_WORDS = {
    "what", "how", "why", "when", "where", "who", "which", "whose", "whom",
    "is", "are", "was", "were", "do", "does", "did", "can", "could",
    "will", "would", "shall", "should", "may", "might", "must",
    "have", "has", "had", "my", "the", "a", "an", "any", "some", "i",
}
# A calendar word (a day/month name, or "today"/"tomorrow"/"yesterday") is
# real vocabulary, never a useful search keyword on its own - and for a
# date-range question specifically, using one as a keyword actively breaks
# retrieval: confirmed live (real-data test, 2026-09), "How much did I spend
# between July 1 and August 3?" extracted "July"/"August" as keywords, but
# source transaction emails write dates abbreviated ("12 Jul, 2026"),  so
# the literal-substring keyword search matched nothing - with the date range
# itself already handled correctly and separately by extract_date_range's
# own since/until filter, silently falling through to the much weaker
# ranked-search fallback lost 2 of 3 real transactions in that exact query.
_DATE_WORDS = {
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "january", "february", "march", "april", "june", "july", "august",
    "september", "october", "november", "december",
    "today", "tomorrow", "yesterday",
}


def _capitalized_candidates(question: str) -> list[str]:
    # A lone capitalized word that only opens the question, with no adjacent
    # capitalized word next to it, is exempt - same false-positive shape
    # already fixed in _find_ungrounded_names (see that function's
    # docstring): confirmed live, "Compare who emailed about Estate Planning
    # versus..." extracted "Compare" itself as a keyword, since it isn't in
    # _SENTENCE_STARTER_WORDS (that list covers question words and auxiliary
    # verbs, not imperatives), polluting retrieval with every unrelated
    # episode that happens to contain the ordinary word "compare". A real
    # multi-word entity name at the question's start ("Estate Planning
    # emails?") is unaffected - the adjacency check keeps both words.
    words = _CAPITALIZED_WORD_RE.findall(question)
    candidates = []
    for i, word in enumerate(words):
        if not (
            word[0].isupper()
            and word.lower() not in _SENTENCE_STARTER_WORDS
            and word.lower() not in _DATE_WORDS
        ):
            continue
        is_question_start = i == 0
        next_is_capitalized = i + 1 < len(words) and words[i + 1][0].isupper()
        if is_question_start and not next_is_capitalized:
            continue
        candidates.append(word)
    return candidates


async def extract_topic_keywords(question: str, *, user_id: uuid.UUID) -> list[str]:
    keywords: list[str] = []
    try:
        client = _default_client(LLMUsage(Feature.RAG_ANSWER, user_id))
        query_settings = get_settings().query
        result = await asyncio.to_thread(
            client.complete,
            EXTRACT_TOPIC_SYSTEM_PROMPT,
            question,
            query_settings.extract_topic_max_tokens,
            temperature=query_settings.llm_temperature,
        )
        result = result.strip()
        if result and result.upper() != "NONE":
            keywords = [keyword.strip() for keyword in result.split(",") if keyword.strip()]
    except Exception:
        logger.warning("topic keyword extraction failed; continuing without keywords", exc_info=True)

    existing_lower = {k.lower() for k in keywords}
    for match in _capitalized_candidates(question):
        if match.lower() not in existing_lower:
            keywords.append(match)
            existing_lower.add(match.lower())
    return keywords


async def extract_relevant_entity_types(question: str, *, user_id: uuid.UUID) -> list[str]:
    try:
        client = _default_client(LLMUsage(Feature.RAG_ANSWER, user_id))
        query_settings = get_settings().query
        result = await asyncio.to_thread(
            client.complete,
            build_extract_entity_types_prompt(),
            question,
            query_settings.extract_topic_max_tokens,
            temperature=query_settings.llm_temperature,
        )
        result = result.strip()
        if not result or result.upper() == "NONE":
            return []
        candidates = [c.strip() for c in result.split(",") if c.strip()]
        return [c for c in candidates if c in ENTITY_TYPES]
    except Exception:
        logger.warning("entity type detection failed; searching all types", exc_info=True)
        return []


async def extract_date_range(question: str, *, user_id: uuid.UUID | None) -> tuple[datetime, datetime] | None:
    try:
        # Full tier, same as synthesis below - query understanding is
        # worth getting right even though it's a narrow extraction task.
        client = _default_client(LLMUsage(Feature.RAG_ANSWER, user_id))
        query_settings = get_settings().query
        result = await asyncio.to_thread(
            client.complete,
            build_extract_date_range_prompt(),
            question,
            query_settings.extract_date_range_max_tokens,
            temperature=query_settings.llm_temperature,
        )
        result = result.strip()
        if not result or result.upper() == "NONE":
            return None
        start_str, end_str = (part.strip() for part in result.split(","))
        start = datetime.fromisoformat(start_str).replace(tzinfo=UTC)
        end = datetime.fromisoformat(end_str).replace(tzinfo=UTC) + timedelta(days=1)
        return start, end
    except Exception:
        logger.warning("date range extraction failed; no date filter", exc_info=True)
        return None


async def extract_comparison_periods(
    question: str, *, user_id: uuid.UUID,
) -> tuple[tuple[str, datetime, datetime], tuple[str, datetime, datetime]] | None:
    """Detects a question comparing two distinct time periods against each
    other ("this month vs last month") - QueryContext only ever held one
    since/until pair, so a comparison question had no way to keep both
    periods straight. Confirmed live (real-data test, 2026-09): asked "what
    did I spend this month compared to last month", the answer labeled
    August transactions "this month" and a different number "last month" -
    backwards, since today is in September. Returns (label, start, end) for
    each period, ordered as named in the question, or None if the question
    doesn't genuinely compare two periods (at most one range, or none).
    """
    try:
        client = _default_client(LLMUsage(Feature.RAG_ANSWER, user_id))
        query_settings = get_settings().query
        result = await asyncio.to_thread(
            client.complete,
            build_extract_comparison_periods_prompt(),
            question,
            query_settings.extract_comparison_periods_max_tokens,
            temperature=query_settings.llm_temperature,
        )
        result = result.strip()
        if not result or result.upper() == "NONE":
            return None
        label_a, start_a, end_a, label_b, start_b, end_b = (
            part.strip() for part in result.split(",")
        )

        def parse(date_str: str) -> datetime:
            return datetime.fromisoformat(date_str).replace(tzinfo=UTC)

        return (
            (label_a, parse(start_a), parse(end_a) + timedelta(days=1)),
            (label_b, parse(start_b), parse(end_b) + timedelta(days=1)),
        )
    except Exception:
        logger.warning("comparison range extraction failed; no comparison", exc_info=True)
        return None


async def expand_keywords_with_aliases(user_id: uuid.UUID, keywords: list[str]) -> list[str]:
    """Expands each keyword to every other real topic name confirmed
    (see wi_consumers/wi_rag/wi_rag_testing/expertise_demo_data/scripts/normalize_topic_names.py) to be the
    same real subject - read-time only, never changes what's stored
    under any episode. Used ONLY to widen what RetrieveByKeyword's graph
    content search is willing to match - the actual answer still comes
    from synthesize_grounded_answer reading real retrieved episode
    content, same as every other question; this never reads the alias
    table as an answer source itself, the same "structured table can
    help you find the right real content, but must never BE the
    answer" line.
    A keyword with no alias at all (the common case) just passes through
    unchanged.
    """
    if not keywords:
        return keywords
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(TopicAlias.canonical_topic, TopicAlias.alias)
            .where(TopicAlias.user_id == user_id)
        )).all()
    if not rows:
        return keywords

    clusters: dict[str, set[str]] = {}
    for canonical, alias in rows:
        clusters.setdefault(canonical, set()).update([canonical, alias])

    keywords_lower = {kw.lower() for kw in keywords}
    expanded = set(keywords)
    for members in clusters.values():
        members_lower = {m.lower() for m in members}
        if keywords_lower & members_lower:
            expanded.update(members)
    return sorted(expanded)


def merge_search_results(results_list: list[SearchResults]) -> SearchResults:
    edges_by_uuid = {}
    nodes_by_uuid = {}
    episodes_by_uuid = {}
    # Communities too: the ranked fallback search returns them, and
    # dropping them here silently lost their summaries from synthesis
    # whenever a keyword/date search had also found something.
    communities_by_uuid = {}
    for results in results_list:
        for edge in results.edges:
            edges_by_uuid[edge.uuid] = edge
        for node in results.nodes:
            nodes_by_uuid[node.uuid] = node
        for episode in results.episodes:
            episodes_by_uuid[episode.uuid] = episode
        for community in results.communities:
            communities_by_uuid[community.uuid] = community
    return SearchResults(
        edges=list(edges_by_uuid.values()),
        nodes=list(nodes_by_uuid.values()),
        episodes=list(episodes_by_uuid.values()),
        communities=list(communities_by_uuid.values()),
    )


def general_knowledge_system_prompt(today: str | None = None) -> str:
    """The prompt plus today's date, rules for answering for this user, and
    the WhatsApp style. Without the date the search model answered
    "bachelor party destinations for December" with December 2023, for a
    user in India it listed Miami and Vegas, and it wrote "### headings"
    and "**bold**", which WhatsApp shows as raw symbols."""
    today = today or f"{datetime.now(UTC):%A, %B} {datetime.now(UTC).day}, {datetime.now(UTC).year}"
    return (
        f"{GENERAL_KNOWLEDGE_SYSTEM_PROMPT}\n\n"
        f"Today is {today}. Use it for anything date-sensitive; never present a past year's dates or events "
        "as upcoming, and don't name a year unless it matters.\n"
        "Answer for this user: if \"About the user\" gives their time zone or place, answer for that country "
        "and city, in its currency and units (e.g. Asia/Kolkata: India, rupees, km), unless they ask about "
        "somewhere else. Use the details from their earlier messages (group size, budget, dates) - don't "
        "answer generically when they already told you.\n"
        "Prices, schedules, rules and news change: use current sources and say \"as of\" the date when it "
        "matters. If you can't find a reliable answer, say so plainly instead of guessing.\n"
        "For a factual claim someone may want to check (a price, a rule, a schedule), end with one line: "
        "Source: <the plain URL>.\n\n"
        f"{WHATSAPP_STYLE}"
    )


async def answer_from_general_knowledge(
    question: str, *, user_id: uuid.UUID, today: str | None = None, about_user: str = "",
) -> str:
    """Uses the search-enabled model (see LLMConfig.search_model) instead
    of the plain fast model - lets the model itself decide, per question,
    whether answering well actually requires searching the live web
    (current events, prices, anything time-sensitive) versus its own
    trained knowledge being enough (e.g. "what's the capital of France"
    needs no search) - no separate classification step, the model makes
    that call the same way a real agent would. Falls back to the plain
    fast model when FEATURE_WEB_SEARCH_ENABLED is off - see
    wi_common.config.FeatureFlags.
    """
    usage = LLMUsage(Feature.AGENT_GENERAL_KNOWLEDGE, user_id)
    client = _search_client(usage) if get_data_access_settings().feature_flags.web_search_enabled else _fast_client(usage)
    result = await asyncio.to_thread(
        client.complete,
        general_knowledge_system_prompt(today),
        f"{question}\n\nAbout the user: {about_user}" if about_user else question,
        get_settings().query.general_knowledge_max_tokens,
    )
    return result.strip() or NOT_FOUND_MESSAGE


_HEADLINE_COUNT_RE = re.compile(r"\b\d+\b")
# Requires a colon immediately before the trailing number - the actual
# "Label: N" breakdown shape this exists for (e.g. "Emails about
# Automotive: 8"). Found live 2026-09: an earlier, looser version
# (bare trailing digits, no colon required) matched a bullet ending in
# nothing but a YEAR ("From Sarah Gonzalez on August 7, 2026") and summed
# three such years into a headline of "6078 emails" - a real date is not
# a count, and nothing about ending in digits makes it one; the colon is
# what actually distinguishes a stated count from an incidental number
# (a date, an amount, a zip code) elsewhere in the sentence.
_BULLET_TRAILING_COUNT_RE = re.compile(r":\s*(\d+)\s*(?:email\(?s?\)?)?\.?\s*$")


def _bullet_breakdown_sum(bullets: list[str]) -> int | None:
    """If EVERY bullet ends in its own "Label: N" count (a breakdown,
    e.g. "Emails about Automotive: 8"), the real total this answer
    describes is their SUM, not how many bullets there are - found live
    2026-09: "what emails did I get in the last 3 months" stated 11
    emails as its headline while its own per-category breakdown bullets
    summed to 34. Returns None when bullets don't look like this shape
    (e.g. plain names, or a number appearing somewhere other than right
    after a trailing colon - see _BULLET_TRAILING_COUNT_RE), so the
    plain bullet-count reconciliation below still applies there.
    """
    if not bullets:
        return None
    counts = []
    for bullet in bullets:
        match = _BULLET_TRAILING_COUNT_RE.search(bullet)
        if match is None:
            return None
        counts.append(int(match.group(1)))
    return sum(counts)


def _reconcile_stated_count(headline: str, bullet_count: int) -> str:
    """The model's headline count and its own bullet list can drift apart
    within one generation - confirmed live (progressive graph-growth test,
    2026-09): a headline stated "You had 4 HDFC transactions" while the
    bullets directly below it correctly listed 5 real, distinct transactions
    with correct amounts/dates/merchants. The bullet list is the enumerated,
    checkable part of the same response; trust its count over a freeform
    number typed into the headline when they disagree - counting a Python
    list is 100% reliable, re-deriving a number while generating prose is
    not. Only touches the FIRST number in the headline, and only when there
    is at least one bullet to count against - a headline whose only number
    is something else entirely (a dollar amount, a date) with zero bullets
    present is left alone.
    """
    if bullet_count == 0:
        return headline
    match = _HEADLINE_COUNT_RE.search(headline)
    if not match or int(match.group()) == bullet_count:
        return headline
    return f"{headline[:match.start()]}{bullet_count}{headline[match.end():]}"


def _format_structured_answer(raw: str) -> str | None:
    """Parses the synthesis call's {"headline", "bullets", "caveat"} JSON
    (see build_synthesize_prompt) into the plain WhatsApp text actually
    sent - a model occasionally wraps the object in markdown fences or
    returns a shape missing "headline" despite the prompt, so this returns
    None (not a raw/garbled string) on any failure, letting the caller
    retry same as an empty/NOT_FOUND response would.
    """
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        # Never log the raw content itself - it's a drafted answer over
        # the user's own real facts (financial/personal data), and this
        # is a log sink, not somewhere that data should land (found via
        # security audit, 2026-09). Length alone is enough to debug a
        # malformed-JSON failure.
        logger.warning("synthesize_grounded_answer: non-JSON response (length=%d)", len(raw))
        return None

    headline = (data.get("headline") or "").strip() if isinstance(data, dict) else ""
    if not headline or headline.upper() == NOT_FOUND_SENTINEL:
        return None

    bullets = [str(b).strip() for b in (data.get("bullets") or []) if str(b).strip()]
    breakdown_sum = _bullet_breakdown_sum(bullets)
    headline = _reconcile_stated_count(headline, breakdown_sum if breakdown_sum is not None else len(bullets))

    lines = [headline]
    for bullet in bullets:
        lines.append(f"• {bullet}")
    caveat = data.get("caveat")
    if caveat:
        lines.append(str(caveat).strip())
    return "\n".join(lines)


# Words a grounding check must never flag as an "ungrounded name" even
# though they're capitalized mid-sentence in a phrased answer - "You"/
# "Your" appear in nearly every reply (second person) and obviously won't
# appear in fact/entity text about OTHER people, and calendar words are
# real vocabulary, not entity names. Kept separate from
# _SENTENCE_STARTER_WORDS (that list serves keyword extraction, a
# different purpose) since "you" isn't a sentence-starter but must still
# never trigger this check.
#
# "yes"/"no" specifically: found live (2026-10) answering a yes/no
# question about a named entity ("Is BlueWave Logistics a real company...",
# "Does Felix Agyemand know...") - the answer naturally starts "Yes,
# BlueWave Logistics..."/"Yes, Felix Agyemand...". The line-start
# exemption below only covers a lone capitalized word with NO capitalized
# word immediately after it, specifically so a real two-word fabricated
# name opening a line still gets caught - but that same rule means "Yes"
# stops being exempt the moment it's followed by a real, legitimately
# capitalized name, and "yes" then fails the literal-substring check since
# source text never spells out the word "yes". Confirmed this silently
# exhausted every retry and fell through to NotFoundFallback's "I don't
# have any information" on a question that had a perfectly good, fully
# grounded answer - not a rare edge case, since starting a yes/no answer
# with "Yes,"/"No," immediately before a real name is an entirely normal
# sentence shape, not a contrived one.
_GROUNDING_CHECK_STOPWORDS = _SENTENCE_STARTER_WORDS | _DATE_WORDS | {
    "you", "your", "yours", "yourself", "this", "that", "these", "those",
    "yes", "no", "yeah", "nope",
}


def _find_ungrounded_names(answer: str, facts: list[str], entities: list[str],
                            messages: list[str], communities: list[str]) -> list[str]:
    """Best-effort hallucination check: every capitalized word in the
    drafted answer should appear SOMEWHERE in the retrieved source text -
    catches a wholly invented name (neither word of it appears anywhere
    in what was actually retrieved), the specific failure mode found in
    golden-dataset testing (2026-09) where fabricated names like "Isabella
    Phillips" were confidently listed alongside real ones. Checks single
    capitalized words, not full names, so it can miss a name built by
    recombining two real words that individually do appear elsewhere in
    the data (a rarer, subtler failure) - and it only catches fabrication,
    not omission (a real name/topic the answer left out).

    A lone capitalized word that only opens its line/bullet, with no
    adjacent capitalized word next to it, is exempt from this check -
    confirmed live: a bulleted answer opened with "Tentative to join..."
    (paraphrasing "not 100% sure, pending schedule" - legitimate synthesis,
    not a fabricated name) and got flagged purely for sitting in that
    position, since the literal word "tentative" never appears verbatim in
    what it was paraphrasing. A real fabricated PERSON name's actual
    signature - two or more consecutive capitalized words, e.g. "Isabella
    Phillips" - is never exempt, even at a line's start, so this narrows the
    false-positive surface without weakening the original documented catch.
    """
    pool = " ".join(facts + entities + messages + communities).lower()

    candidates: list[str] = []
    for line in answer.split("\n"):
        text = line[2:] if line.startswith("• ") else line
        # _CAPITALIZED_WORD_RE (despite the name) matches ANY alphabetic word -
        # the isupper() filter below must be applied per word, same reasoning
        # as _capitalized_candidates()'s own (different-purpose) use of it:
        # without it, every ordinary lowercase word in the answer ("spent",
        # "money") gets checked as if it were a name, since it won't appear
        # verbatim in a short fact string either - a real bug caught by this
        # module's own tests, not a hypothetical.
        words = _CAPITALIZED_WORD_RE.findall(text)
        for i, word in enumerate(words):
            if not word[0].isupper():
                continue
            is_line_start = i == 0
            next_is_capitalized = i + 1 < len(words) and words[i + 1][0].isupper()
            if is_line_start and not next_is_capitalized:
                continue
            candidates.append(word)

    flagged = []
    for c in candidates:
        lower = c.lower()
        if len(c) <= 2 or lower in _GROUNDING_CHECK_STOPWORDS or lower in pool:
            continue
        # A simple English plural of a real, grounded name - found live
        # (2026-10): asked whether two differently-identified people
        # shared one name, a fully correct answer naturally said "two
        # different Amara Chens" (pluralizing the real surname "Chen" to
        # refer to both of them at once). The literal string "chens"
        # never appears anywhere in source text (nothing is ever plural
        # there), so this real, grounded name failed the exact-substring
        # check purely because of ordinary English pluralization, not
        # because anything was fabricated - same silent-NotFoundFallback
        # failure as the "yes"/"no" case above, different trigger.
        if lower.endswith("s") and lower[:-1] in pool:
            continue
        flagged.append(c)
    return flagged


# Strict JSON-schema response_format (OpenAI's constrained-decoding
# feature, not just "any valid JSON") for the {"headline", "bullets",
# "caveat"} shape both synthesize_grounded_answer and
# synthesize_structured_answer's generic fallback rely on - guarantees
# this exact shape by construction, eliminating the "valid JSON but wrong
# shape" and "not JSON at all" failure classes outright rather than only
# retrying after the fact (found via the golden suite: a real case hit
# non-JSON output on every one of its retry attempts).
_STRUCTURED_ANSWER_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "structured_answer",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "headline": {"type": "string"},
                "bullets": {"type": "array", "items": {"type": "string"}},
                "caveat": {"type": ["string", "null"]},
            },
            "required": ["headline", "bullets", "caveat"],
            "additionalProperties": False,
        },
    },
}


def _numbered_section(label: str, items: list[str]) -> str | None:
    if not items:
        return None
    numbered = "\n".join(f"{i + 1}. {item}" for i, item in enumerate(items))
    return f"{label}:\n{numbered}"


async def _first_grounded_answer(
    client: LLMClient,
    system_prompt: str,
    prompt: str,
    sources: tuple[list[str], list[str], list[str], list[str]],
    query_settings: QueryConfig,
) -> str | None:
    """Up to synthesize_max_attempts tries for a well-formed answer that names
    no one absent from `sources` (facts, entities, messages, communities)."""
    for _ in range(query_settings.synthesize_max_attempts):
        result = await asyncio.to_thread(
            client.complete,
            system_prompt,
            prompt,
            query_settings.synthesize_max_tokens,
            _STRUCTURED_ANSWER_RESPONSE_FORMAT,
            query_settings.llm_temperature,
        )
        result = result.strip()
        if not result:
            continue
        formatted = _format_structured_answer(result)
        if not formatted:
            continue
        ungrounded = _find_ungrounded_names(formatted, *sources)
        if not ungrounded:
            return formatted
        # Not logging the actual flagged word(s) - they can be a real
        # third-party person's name (found via security audit,
        # 2026-09: personal data landing in application logs). The
        # count is enough to see the check is firing without writing
        # anyone's name to a log stream.
        logger.warning(
            "synthesize_grounded_answer: %d possible fabricated name(s), retrying",
            len(ungrounded),
        )
    # Every attempt still had a suspected fabrication - a confident
    # wrong name is worse than no answer, so this falls through to
    # NotFoundFallback's honest message rather than risk shipping one.
    return None


async def synthesize_grounded_answer(  # noqa: PLR0913 - step06 and the grounding tests pass these retrieval lists by name
    question: str,
    facts: list[str],
    entities: list[str],
    messages: list[str],
    communities: list[str] | None = None,
    comparison_periods: list[tuple[str, datetime, datetime]] | None = None,
    completeness_caveat: str | None = None,
    *,
    user_id: uuid.UUID,
) -> str | None:
    communities = communities or []
    if not facts and not entities and not messages and not communities:
        # Still worth a real answer, not NotFoundFallback's generic
        # message, when the only reason there's nothing here yet is that
        # ingestion hasn't caught up - "nothing found" and "nothing
        # imported yet" are different situations and shouldn't read the
        # same to the user.
        return completeness_caveat

    sections = [
        section for section in (
            _numbered_section("Facts", facts),
            _numbered_section("Entities", entities),
            _numbered_section("Messages", messages),
            _numbered_section("Communities", communities),
        ) if section
    ]
    if completeness_caveat:
        sections.append(f"Data completeness note:\n{completeness_caveat}")
    prompt = f"Question: {question}\n\n" + "\n\n".join(sections)
    system_prompt = build_synthesize_prompt(comparison_periods=comparison_periods)
    query_settings = get_settings().query
    try:
        client = _default_client(LLMUsage(Feature.RAG_ANSWER, user_id))
        return await _first_grounded_answer(
            client, system_prompt, prompt, (facts, entities, messages, communities), query_settings,
        )
    except Exception:
        # None, not a message string - the old fallback here dumped the
        # raw retrieved facts/entities/messages verbatim, which for a
        # question the retrieval step only loosely matched (e.g. a
        # generic, off-topic question that still pulled in some unrelated
        # personal-data fragments) read as confusing noise, not an answer.
        # Returning None instead of a string lets the pipeline fall
        # through correctly: GeneralKnowledgeFallback still gets a chance
        # for a GENERAL_QUESTION (and _answer_and_reply's own catch-all
        # gives a clear apology if that also fails), and NotFoundFallback's
        # message covers a PERSONAL_QUESTION - returning any string here
        # would short-circuit both and strand a general question on a
        # personal-data-flavored failure.
        logger.exception("synthesize_grounded_answer failed")
        return None
