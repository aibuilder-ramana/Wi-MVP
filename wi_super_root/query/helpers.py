"""Low-level helpers - one LLM/graph call each, no pipeline awareness.
Steps (see steps/) call these; the steps are what know the order and the
short-circuiting.
"""
import asyncio
import json
import logging
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

from graphiti_core.search.search_config import SearchResults
from llm_gateway.clients import LLMClient, build_client
from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.graphiti.ontology import ENTITY_TYPES

from ..config import get_settings
from ..prompts import (
    build_classify_structured_intent_prompt,
    CLASSIFY_SYSTEM_PROMPT,
    EXTRACT_TOPIC_SYSTEM_PROMPT,
    GENERAL_KNOWLEDGE_SYSTEM_PROMPT,
    NOT_FOUND_SENTINEL,
    build_extract_comparison_periods_prompt,
    build_extract_date_range_prompt,
    build_extract_entity_types_prompt,
    build_resolve_keyword_to_category_prompt,
    build_synthesize_prompt,
    build_synthesize_structured_prompt,
)

logger = logging.getLogger("wi_super_root")


def _default_client() -> LLMClient:
    cfg = get_settings().llm
    return build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url)


def _fast_client() -> LLMClient:
    cfg = get_settings().llm
    return build_client(cfg.provider, cfg.fast_model or cfg.model, cfg.api_key, cfg.base_url)


def _search_client() -> LLMClient:
    """Only for answer_from_general_knowledge - see LLMConfig.search_model's
    docstring for why this is a model swap, not a provider swap.
    """
    cfg = get_settings().llm
    return build_client(cfg.provider, cfg.search_model or cfg.model, cfg.api_key, cfg.base_url)


NOT_FOUND_MESSAGE = (
    "I don't have any information about that yet. Try asking again once "
    "your Gmail/Calendar have synced, or ask something else."
)

UNCLEAR_MESSAGE = "I don't understand the question."

WRITE_ACTION_MESSAGE = "I don't support write actions as of now."


async def classify_message(text: str) -> str:
    try:
        client = _fast_client()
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


def _capitalized_candidates(question: str) -> List[str]:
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


async def extract_topic_keywords(question: str) -> List[str]:
    keywords: List[str] = []
    try:
        client = _fast_client()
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
        pass

    existing_lower = {k.lower() for k in keywords}
    for match in _capitalized_candidates(question):
        if match.lower() not in existing_lower:
            keywords.append(match)
            existing_lower.add(match.lower())
    return keywords


async def _classify_structured_intent_once(
    prompt: str, question: str, max_tokens: int, temperature: float,
) -> Optional[dict]:
    """One sample of the classification call - the unreliable unit that
    classify_structured_intent's self-consistency wrapper below calls
    several times and merges, instead of trusting a single sample.
    """
    try:
        client = _fast_client()
        result = await asyncio.to_thread(
            client.complete, prompt, question, max_tokens, {"type": "json_object"}, temperature,
        )
        data = json.loads(result.strip())
        if not isinstance(data, dict) or not data.get("domain"):
            return None
        return data
    except Exception:
        return None


async def _resolve_keyword_to_category(
    keyword: str, categories: dict, query_settings,
) -> Optional[str]:
    """Does this one unresolved topic_keyword actually mean one of the
    real, known categories, just worded differently than any example it
    was shown ("tech stuff" -> technology)? See
    build_resolve_keyword_to_category_prompt's docstring for why this is
    its own call, and classify_structured_intent for where it's used.

    Samples resolve_keyword_category_samples times and promotes on ANY
    sample resolving to a real category (union-style, same reasoning as
    _merge_structured_intent_samples: an omission - this call saying null
    when it should have named a category - is the likely failure mode,
    not a false category appearing from nowhere, so a single hit should
    win over several misses).
    """
    prompt = build_resolve_keyword_to_category_prompt(categories)
    category_by_lower = {c.lower(): c for c in categories}

    async def _once() -> Optional[str]:
        try:
            client = _fast_client()
            result = await asyncio.to_thread(
                client.complete, prompt, keyword,
                query_settings.resolve_keyword_category_max_tokens,
                {"type": "json_object"}, query_settings.llm_temperature,
            )
            data = json.loads(result.strip())
            category = data.get("category") if isinstance(data, dict) else None
            return category_by_lower.get((category or "").lower())
        except Exception:
            return None

    samples = await asyncio.gather(*[
        _once() for _ in range(query_settings.resolve_keyword_category_samples)
    ])
    return next((s for s in samples if s), None)


# Fields whose value is "any of these named things" (a list, or a bare
# string meaning a list of one) - an omitted entry here is the specific
# failure this session confirmed live (2026-09): "who emailed about both
# finance and travel" sometimes came back category=["finance","travel"],
# sometimes just category="finance", silently dropping the second one,
# on the IDENTICAL question against IDENTICAL data. Merged by union
# (below), not majority vote, since an omission on one sample rarely
# repeats on every sample, but a real hit on even one sample is real.
_LIST_MERGE_FIELDS = {"category", "topic_keywords", "banks", "exclude_category", "exclude_topic_keywords"}

# Of the list-merge fields, only "category"/"exclude_category" are
# schema-allowed to collapse to a bare string when there's just one value
# ("category": "<name>" or ["<name>", "<name>"] or null) - "topic_keywords"
# and "banks" are ALWAYS a list, even with one item ("topic_keywords":
# ["..."] or []). Collapsing those to a bare string too (found 2026-09)
# fed a string where every downstream caller expects a list straight into
# RunStructuredQuery - harmless where it happened to get ignored, a
# silent wrong answer wherever it didn't.
_BARE_STRING_ALLOWED_FIELDS = {"category", "exclude_category"}


def _merge_structured_intent_samples(samples: List[dict]) -> dict:
    """Combines N independently-sampled classifications of the SAME
    question into one, rather than trusting whichever single sample
    happened to come back. Why this is needed at all: an LLM call is a
    probability sampler, not a deterministic lookup, even at
    temperature 0 - floating-point non-associativity in batched
    inference can flip which of two similarly-likely continuations a
    call lands on, run to run, for the exact same prompt. Asking N times
    and combining doesn't make any single sample more reliable, but it
    makes one sample's bad luck very unlikely to become the final
    answer, because the failure has to repeat identically across every
    sample to survive the merge.

    List-shaped fields (_LIST_MERGE_FIELDS) union every value ANY sample
    returned - matches this codebase's existing "extract more, not less"
    philosophy elsewhere (see GraphitiConfig's search-threshold fields).
    Every other field takes whichever value the MAJORITY of samples
    agreed on, ties broken by sample order (first sample among the tied
    values wins) - a single-value field like "domain" or "intersection"
    has no sensible "union", so consensus is the only lever available.
    """
    from .structured._shared import _category_list

    all_keys = {key for sample in samples for key in sample}
    merged: dict = {}
    for key in all_keys:
        values = [sample.get(key) for sample in samples]
        if key in _LIST_MERGE_FIELDS:
            seen: dict = {}
            for value in values:
                for item in _category_list(value):
                    seen.setdefault(item.lower(), item)
            names = list(seen.values())
            if not names:
                merged[key] = None
            elif len(names) == 1 and key in _BARE_STRING_ALLOWED_FIELDS:
                merged[key] = names[0]
            else:
                merged[key] = names
        else:
            non_null = [v for v in values if v is not None]
            if not non_null:
                merged[key] = None
                continue
            # A scalar field's value is occasionally itself a list (e.g.
            # "compare_categories": ["finance", "travel"], where the PAIR
            # as a whole is what samples either agree or disagree on, not
            # something to union piecewise the way _LIST_MERGE_FIELDS
            # does) - lists aren't hashable, so Counter needs a hashable
            # stand-in to tally votes, converted back after picking a
            # winner.
            hashable = [tuple(v) if isinstance(v, list) else v for v in non_null]
            counts = Counter(hashable)
            top_count = counts.most_common(1)[0][1]
            winners = {v for v, c in counts.items() if c == top_count}
            winner = next(v for v in hashable if v in winners)
            merged[key] = list(winner) if isinstance(winner, tuple) else winner
    return merged


async def classify_structured_intent(user_id, question: str) -> Optional[dict]:
    """Does this question need a code-computed count/sum/comparison/
    existence check/enumeration, rather than an LLM reading a fact list?
    Returns the parsed plan dict, or None on any failure/no-match (falls
    through to the normal free-text pipeline exactly as before this
    existed - this call can only ever ADD a safer path, never remove the
    existing one).

    Runs the classification prompt query_settings.classify_structured_samples
    times (concurrently, so no added latency from sequencing) and merges
    the results (_merge_structured_intent_samples) instead of trusting a
    single sample - see that function's docstring for why a single LLM
    call here isn't reliable enough on its own, confirmed live 2026-09.
    """
    try:
        from .structured._shared import _category_list, known_categories_with_examples

        categories = await known_categories_with_examples(user_id)
        query_settings = get_settings().query
        prompt = build_classify_structured_intent_prompt(categories)

        samples = await asyncio.gather(*[
            _classify_structured_intent_once(
                prompt, question, query_settings.classify_structured_max_tokens,
                query_settings.llm_temperature,
            )
            for _ in range(query_settings.classify_structured_samples)
        ])
        valid_samples = [s for s in samples if s]
        if not valid_samples:
            return None

        data = _merge_structured_intent_samples(valid_samples)
        category_by_lower = {c.lower(): c for c in categories}

        # Code-level validation, not another prompt tweak to hope works:
        # drop any "category" value that isn't actually one of the real,
        # known categories - found 2026-09 that even an explicit "never
        # invent a category" instruction didn't reliably stop the
        # classifier inventing a plausible-sounding one next to a real
        # one (e.g. "parenting or childcare" -> ["parenting", "childcare"],
        # though "childcare" isn't a real category here). Prompt wording
        # is advisory; this check is the actual guarantee, the same way
        # topics/extractor.py validates a category against this same list
        # at ingestion time instead of trusting the model not to invent
        # one there either.
        if data.get("category"):
            real = [c for c in _category_list(data["category"]) if c.lower() in category_by_lower]
            data["category"] = (real[0] if len(real) == 1 else real) if real else None

        # Same validation for "compare_categories" (domain=category_comparison) -
        # a comparison needs exactly two REAL, different categories to mean
        # anything; drop the whole comparison (not just the invented half)
        # if it doesn't have that, since "finance vs <invented>" isn't a
        # comparison RunStructuredQuery's own guard (checks for a truthy
        # "compare_categories") would catch - it would just silently
        # compare against zero matches for the fake one.
        if data.get("compare_categories"):
            real_compare = [
                c for c in _category_list(data["compare_categories"]) if c.lower() in category_by_lower
            ]
            data["compare_categories"] = real_compare if len(real_compare) == 2 else None

        # Same validation for "exclude_category" - an invented excluded
        # category would just silently exclude nobody (since nothing
        # real has that category), masking the exclusion as a no-op
        # rather than surfacing that it never applied.
        if data.get("exclude_category"):
            real_exclude = [
                c for c in _category_list(data["exclude_category"]) if c.lower() in category_by_lower
            ]
            data["exclude_category"] = (
                (real_exclude[0] if len(real_exclude) == 1 else real_exclude) if real_exclude else None
            )

        # Code-level cross-check, not another prompt tweak to hope works:
        # if a "topic_keywords" entry is itself, verbatim, the name of a
        # real category, promote it - found 2026-09 that the classifier
        # sometimes put an EXACT category name (e.g. "technology") into
        # topic_keywords anyway despite explicit prompt instructions not
        # to, silently narrowing a broad-category count down to a literal
        # text-substring search and undercounting badly (42 real senders
        # found as 13). A case-insensitive exact match against the known,
        # real taxonomy is unambiguous - no LLM judgment call needed here.
        # Deliberately NOT extended to match a category's real example
        # TOPICS too (tried 2026-09, reverted): "Mortgages"/"Skiing" are
        # real topics under "finance"/"hobbies", but promoting a specific
        # named topic up to its whole parent category is simply wrong -
        # "who emailed about mortgages" silently became "who emailed about
        # ANY finance topic" (18 real senders overcounted to 43). A
        # keyword equal to the category's own name means the user meant
        # the broad area; a keyword equal to one narrow topic inside it
        # does not. Applied once, after merging, so a category the union
        # already promoted from one sample's keywords isn't re-processed
        # N times.
        #
        # MERGES into an existing category rather than only filling an
        # empty one - found live 2026-09: "who emailed about both finance
        # and travel" sometimes classified as category="finance" PLUS
        # topic_keywords=["travel"] (not category=["finance","travel"]),
        # and because category was already non-empty, this promotion
        # never ran for "travel" at all. Left as a literal keyword,
        # "travel" then matched via the supplementary path's
        # text-substring search - which caught Elena Shaw's immigration
        # email merely warning "hold off on any international travel,"
        # nothing actually about the travel category - turning a verified
        # 0-person intersection into a false 1.
        keywords = data.get("topic_keywords") or []
        if keywords:
            existing_categories = _category_list(data.get("category"))
            existing_lower = {c.lower() for c in existing_categories}
            promoted, remaining = [], []
            for kw in keywords:
                real_category = category_by_lower.get(kw.lower())
                if real_category and real_category.lower() not in existing_lower:
                    promoted.append(real_category)
                    existing_lower.add(real_category.lower())
                else:
                    remaining.append(kw)
            if promoted:
                merged_categories = existing_categories + promoted
                data["category"] = merged_categories[0] if len(merged_categories) == 1 else merged_categories
                data["topic_keywords"] = remaining

        # Second-pass verification for whatever's STILL a bare keyword -
        # found live 2026-09 that the exact-match checks above only catch
        # a keyword that IS the category's own name verbatim; a casual
        # paraphrase the model wasn't given as an example ("tech stuff",
        # "cars", "my kids", "my dog", "fixing up the house") sailed
        # straight through unresolved and matched nothing as literal text
        # - a 0-for-5 failure rate across one quick spot check, not a rare
        # edge case. See build_resolve_keyword_to_category_prompt's
        # docstring for why this is its own focused call rather than more
        # examples piled onto the main prompt (which already carries a
        # dozen other fields to get right at once, and in practice kept
        # failing on exactly the paraphrases it hadn't been shown).
        remaining_keywords = data.get("topic_keywords") or []
        if remaining_keywords:
            from .structured._shared import known_topic_names

            real_topic_names = {t.lower() for t in await known_topic_names(user_id)}
            still_unresolved = [
                kw for kw in remaining_keywords
                if kw.lower() not in real_topic_names
            ]
            if still_unresolved:
                resolved_categories = await asyncio.gather(*[
                    _resolve_keyword_to_category(kw, categories, query_settings) for kw in still_unresolved
                ])
                existing_categories = _category_list(data.get("category"))
                existing_lower = {c.lower() for c in existing_categories}
                promoted2, still_remaining = [], []
                for kw, resolved in zip(still_unresolved, resolved_categories):
                    if resolved and resolved.lower() not in existing_lower:
                        promoted2.append(resolved)
                        existing_lower.add(resolved.lower())
                    else:
                        still_remaining.append(kw)
                if promoted2:
                    resolved_set = {kw.lower() for kw, r in zip(still_unresolved, resolved_categories) if r}
                    merged_categories = existing_categories + promoted2
                    data["category"] = (
                        merged_categories[0] if len(merged_categories) == 1 else merged_categories
                    )
                    data["topic_keywords"] = [
                        kw for kw in remaining_keywords if kw.lower() not in resolved_set
                    ]

        return data
    except Exception:
        logger.exception("classify_structured_intent failed, falling back to free-text pipeline")
        return None


def _format_cross_type_answer(result: dict) -> Optional[str]:
    """Deterministic formatting for the cross_type (email + calendar
    combined) result shape - bypasses the LLM phrasing call entirely.
    Found necessary 2026-09: even with an explicit "every given field
    must appear" instruction, the phrasing LLM repeatedly dropped the
    event list and only mentioned the email senders. Combining two known
    lists into readable text is a mechanical formatting task, not one
    needing language judgment - a template can't forget a field it's
    hardcoded to always include, and it's also free (no LLM call at all).

    Both empty still returns a real answer, not None - same "a confident
    zero is a real answer, not a data gap" fix already applied to the
    other count-shaped formatters here. RunStructuredQuery only ever
    calls compute_cross_type_result with real criteria, so 0 email(s)
    and 0 meeting(s) is always a genuinely checked "nothing matches this
    topic in either," not an unset/ambiguous result.
    """
    senders = result.get("email_senders") or []
    titles = result.get("event_titles") or []
    lines = [f"{len(senders)} email(s) and {len(titles)} meeting(s) found."]
    if senders:
        lines.append(f"• Emails from: {', '.join(senders)}")
    if titles:
        counts: dict = {}
        for t in titles:
            counts[t] = counts.get(t, 0) + 1
        title_parts = [f"{t} (x{c})" if c > 1 else t for t, c in counts.items()]
        lines.append(f"• Meetings: {', '.join(title_parts)}")
    return "\n".join(lines)


def _format_most_recent_answer(result: dict) -> Optional[str]:
    """Deterministic formatting for compute_most_recent_result's
    {"found", "sender", "date"} shape - same reasoning as the other
    formatters here.
    """
    if not result.get("found"):
        return None
    return f"{result['sender']} - {result['date']}."


def _format_topics_for_person_answer(result: dict) -> Optional[str]:
    """Deterministic formatting for the topics_for_person result shape -
    same reasoning as _format_cross_type_answer above. Found 2026-09: even
    when compute_topics_for_person correctly found every real topic, the
    free-text phrasing LLM kept collapsing the list down to a bare
    "Topics: X, Y" line with no detail, failing grading that expected each
    topic's own detail to actually appear - a template can't drop a detail
    field it's hardcoded to always print for every topic in the list.
    """
    person = result.get("person")
    topics = result.get("topics") or []
    if not topics:
        return f"I don't see anything from {person} yet." if person else None
    lines = [f"{person} has emailed/met about {len(topics)} topic(s):"]
    for t in topics:
        topic = t.get("topic") if isinstance(t, dict) else t
        detail = (t.get("detail") if isinstance(t, dict) else "") or ""
        lines.append(f"• {topic} - {detail}" if detail else f"• {topic}")
    return "\n".join(lines)


def _format_person_topic_answer(result: dict) -> Optional[str]:
    """Deterministic formatting for compute_person_topic_result's
    {"person", "exists", "matching_topics"} shape - a scoped yes/no, not
    compute_topics_for_person's unfiltered topic list or
    compute_people_result's unfiltered sender list (see
    compute_person_topic_result's own docstring for the live case this
    was built for).
    """
    person = result.get("person")
    matching = result.get("matching_topics") or []
    if not result.get("exists"):
        return f"No, I don't see anything from {person} about that."
    lines = [f"Yes - {person} emailed about that ({len(matching)} topic(s)):"]
    for t in matching:
        topic = t.get("topic") if isinstance(t, dict) else t
        detail = (t.get("detail") if isinstance(t, dict) else "") or ""
        lines.append(f"• {topic} - {detail}" if detail else f"• {topic}")
    return "\n".join(lines)


def _format_event_history_answer(result: dict) -> Optional[str]:
    """Deterministic formatting for compute_event_history_result - same
    "don't trust free-text phrasing with an exact computed fact" reasoning
    as the other formatters above.

    Branches on "question_type" (set by step03b from the classifier's own
    read of the question, see its comment) rather than always giving the
    fullest answer the computed facts allow: a plain "when is X" must
    state ONLY the current time, never a superseded one even truthfully in
    passing - mentioning it answers a question about history the user
    didn't ask, and reads as though the meeting still has two valid times.
    Only a question that actually asked about rescheduling gets that detail.
    """
    title = result.get("title")
    if not result.get("found"):
        return f'I don\'t have a meeting called "{title}" on record.' if title else None
    when = result.get("current_start_time", "")

    if result.get("question_type") != "history":
        return f'"{title}" is scheduled for {when}.'

    if not result.get("was_rescheduled"):
        return f'No - "{title}" has not been rescheduled. It\'s scheduled for {when}.'
    count = result.get("reschedule_count", 0)
    superseded = result.get("superseded_start_times") or []
    lines = [
        f'Yes - "{title}" has been rescheduled {count} time(s). '
        f"It's currently scheduled for {when}.",
    ]
    if superseded:
        lines.append(f"• Previously scheduled for: {', '.join(superseded)}")
    return "\n".join(lines)


def _format_event_attendees_answer(result: dict) -> Optional[str]:
    """Deterministic formatting for compute_event_attendees_result - the
    attendee list is already exact (straight from CalendarEvent.attendees,
    see that function's docstring for why this replaced free-text
    retrieval), so this is pure phrasing, not judgment.
    """
    title = result.get("title")
    if not result.get("found"):
        return f'I don\'t have a meeting called "{title}" on record.' if title else None
    attendees = result.get("attendees") or []
    if not attendees:
        return f'"{title}" has no attendees on record.'
    return f'{", ".join(attendees)} {"is" if len(attendees) == 1 else "are"} attending "{title}".'


def _format_people_answer(result: dict) -> Optional[str]:
    """Deterministic formatting for compute_people_result's {"count",
    "names"} shape - same "don't trust free-text phrasing with an exact
    computed fact" reasoning as the other formatters here. Found
    necessary via the golden suite: even with an explicit "name exactly
    these N people, not more, not fewer" instruction, the phrasing LLM
    invented an extra name that doesn't exist anywhere in the graph,
    turning a correct 6-person list into a wrong 7-person one. A template
    can't invent a name it's just printing from a list it was given.

    count==0 still returns a real answer, not None - RunStructuredQuery
    only ever calls compute_people_result when real criteria (keywords or
    category) were given, so a zero here is always a confidently computed
    "checked, and nobody matches," never "we had nothing to search on."
    Same "a confident zero is a real answer, not a data gap" fix already
    applied to _format_finance_answer (see its docstring) - found live
    2026-09 via the fixed finance/travel intersection query: a correct
    count of 0 was falling through to this function returning None, which
    the caller then reported as generic NOT_FOUND, indistinguishable from
    a genuine miss.
    """
    count = result.get("count", 0)
    names = result.get("names") or []
    if count == 0:
        return "0 people found."
    return f"{count} people found.\n• {', '.join(names)}"


def _format_frequency_answer(result: dict) -> Optional[str]:
    """Deterministic formatting for compute_frequency_result's {"ranked":
    [{"name", "count"}, ...]} shape - a real per-sender count, computed
    in code, not an LLM guessing a ranking from a fact list (see
    compute_frequency_result's own docstring for the live case - a flat,
    unordered list that silently never actually counted anything).
    """
    ranked = result.get("ranked") or []
    if not ranked:
        return "0 people found."
    top_count = ranked[0]["count"]
    top_names = [r["name"] for r in ranked if r["count"] == top_count]
    headline = (
        f"{', '.join(top_names)} emailed the most ({top_count} email(s) each)."
        if len(top_names) > 1
        else f"{top_names[0]} emailed the most ({top_count} email(s))."
    )
    lines = [headline]
    for r in ranked:
        lines.append(f"• {r['name']}: {r['count']} email(s)")
    return "\n".join(lines)


def _format_category_comparison_answer(result: dict) -> Optional[str]:
    """Deterministic formatting for compute_category_comparison_result's
    {"category_counts": {name: count}} shape - the comparison itself
    (more/fewer/equal) is a direct comparison of two already-exact
    numbers, not something that needs an LLM's judgment, and stating it
    in code guarantees the headline can never contradict the per-category
    counts that justify it (found live 2026-09: free-text synthesis for
    this exact question stated 2 emails about travel in its headline and
    15 in its own next line, about the same category).
    """
    raw_counts = result.get("category_counts") or {}
    if not raw_counts:
        return None
    # Category names are stored as lowercase_underscore slugs (the real
    # taxonomy's own form - see normalize_topic_categories) - readable
    # here only, never changing the key used to look the count back up.
    counts = {category.replace("_", " "): count for category, count in raw_counts.items()}
    lines = [f"• {category}: {count} email(s)" for category, count in counts.items()]
    if len(counts) != 2:
        return "\n".join(lines)
    (cat_a, n_a), (cat_b, n_b) = list(counts.items())
    if n_a == n_b:
        headline = f"You get about the same number of emails about {cat_a} and {cat_b} ({n_a} each)."
    else:
        more_cat, more_n = (cat_a, n_a) if n_a > n_b else (cat_b, n_b)
        less_cat, less_n = (cat_b, n_b) if n_a > n_b else (cat_a, n_a)
        headline = f"You get more emails about {more_cat} ({more_n}) than {less_cat} ({less_n})."
    return headline + "\n" + "\n".join(lines)


def _format_finance_answer(result: dict) -> Optional[str]:
    """Deterministic formatting for compute_finance_result's metric-tagged
    shapes - same "don't trust free-text phrasing with an exact computed
    fact" reasoning as the other formatters here, with one addition: the
    generic LLM phrasing prompt (build_synthesize_structured_prompt) is
    told to treat an empty/zero/false result as NOT_FOUND, which conflates
    "we checked and the real answer is zero/no" with "we have no data on
    this at all" - a confidently computed zero is a real, complete answer,
    not a data gap. Found via the golden suite: "Have I made any payments
    to NETFLIX?" correctly computed exists=False, then got phrased as "I
    don't have any information about that yet" - indistinguishable from a
    genuine miss, when the correct reply is a confident no.
    """
    metric = result.get("metric")
    merchant = result.get("merchant")
    bank = result.get("bank")
    label = f" at {merchant}" if merchant else (f" on {bank}" if bank else "")

    if metric == "existence":
        if not result.get("exists"):
            return f"No, I don't see any payments to {merchant}." if merchant else "No matching payments found."
        count = result.get("count", 0)
        total = result.get("total", 0)
        return f"Yes - {count} payment(s){label} totaling {total}."

    if metric == "compare_banks":
        rows = result.get("results") or []
        if not rows:
            return "No transactions found."
        lines = [f"• {r['bank']}: {r['total']} across {r['count']} transaction(s)" for r in rows]
        return "Bank comparison:\n" + "\n".join(lines)

    if metric == "top_merchant":
        if not result.get("merchant"):
            return "No transactions found."
        return f"{result['merchant']} - {result.get('total', 0)} total."

    if metric == "max_transaction":
        if not result.get("merchant"):
            return "No transactions found."
        date_part = f" on {result['date']}" if result.get("date") else ""
        return f"{result.get('amount', 0)} at {result['merchant']}{date_part}."

    if metric == "count":
        count = result.get("count", 0)
        if count == 0:
            return f"No transactions found{label or ' for that'}."
        return f"{count} transaction(s) found{label}."

    # sum (default)
    total = result.get("total", 0)
    count = result.get("count", 0)
    if count == 0:
        return f"You haven't spent anything{label or ' on that'} in that period."
    return f"You spent {total}{label} across {count} transaction(s)."


def _format_events_answer(result: dict) -> Optional[str]:
    """Deterministic formatting for compute_events_result/
    compute_all_events_result's {"count", "titles"} shape - same "don't
    trust free-text phrasing with an exact computed fact" reasoning as the
    other formatters here, but found necessary for a sharper reason too:
    a real account's "list everything" answer can run to 100+ titles
    (confirmed 2026-09, a real 107-event result), which blew straight
    through the LLM phrasing call's max_tokens budget mid-JSON and made
    the whole answer silently fail as unparseable, discarding a
    computation that had actually succeeded. A template has no token
    budget to blow - it just caps the list itself instead.

    count==0 still returns a real answer, not None - same "a confident
    zero is a real answer, not a data gap" fix already applied to
    _format_people_answer/_format_finance_answer, just never carried over
    here (found live 2026-09 testing: "what meetings do I have" on an
    account with genuinely zero calendar events fell through to generic
    NOT_FOUND instead of a confident "0 meetings found"). RunStructuredQuery
    only ever calls compute_events_result with real criteria, or
    compute_all_events_result for a genuine "list everything" - either
    way a zero here is always a real, checked answer.
    """
    count = result.get("count", 0)
    titles = result.get("titles") or []
    if count == 0:
        return "0 meetings found."
    shown = titles[:15]
    lines = [f"{count} meeting(s) found."]
    if shown:
        suffix = f", and {len(titles) - len(shown)} more" if len(titles) > len(shown) else ""
        lines.append(f"• {', '.join(shown)}{suffix}")
    return "\n".join(lines)


async def synthesize_structured_answer(question: str, structured_result: dict) -> Optional[str]:
    """Phrases an already-exact, code-computed result - never asked to
    recompute/enumerate anything itself, see build_synthesize_structured_prompt.
    """
    if "email_senders" in structured_result and "event_titles" in structured_result:
        return _format_cross_type_answer(structured_result)
    if "person" in structured_result and "exists" in structured_result:
        return _format_person_topic_answer(structured_result)
    if "person" in structured_result and "topics" in structured_result:
        return _format_topics_for_person_answer(structured_result)
    if "attendees" in structured_result and "title" in structured_result:
        return _format_event_attendees_answer(structured_result)
    if "found" in structured_result and "title" in structured_result:
        return _format_event_history_answer(structured_result)
    if "found" in structured_result and "sender" in structured_result:
        return _format_most_recent_answer(structured_result)
    if "count" in structured_result and "titles" in structured_result:
        return _format_events_answer(structured_result)
    if "count" in structured_result and "names" in structured_result:
        return _format_people_answer(structured_result)
    if "ranked" in structured_result:
        return _format_frequency_answer(structured_result)
    if "category_counts" in structured_result:
        return _format_category_comparison_answer(structured_result)
    if "metric" in structured_result:
        return _format_finance_answer(structured_result)

    prompt = f"Question: {question}\n\nComputed result (JSON):\n{json.dumps(structured_result)}"
    system_prompt = build_synthesize_structured_prompt()
    query_settings = get_settings().query
    try:
        client = _default_client()
        result = await asyncio.to_thread(
            client.complete,
            system_prompt,
            prompt,
            query_settings.synthesize_structured_max_tokens,
            _STRUCTURED_ANSWER_RESPONSE_FORMAT,
            query_settings.llm_temperature,
        )
        return _format_structured_answer(result.strip())
    except Exception:
        logger.exception("synthesize_structured_answer failed")
        return None


async def extract_relevant_entity_types(question: str) -> List[str]:
    try:
        client = _fast_client()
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
        return []


async def extract_date_range(question: str) -> Optional[Tuple[datetime, datetime]]:
    try:
        # Narrow, low-ambiguity parsing ("last week" -> dates) - the fast
        # tier, not the model reserved for the harder synthesis step below.
        client = _fast_client()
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
        start = datetime.fromisoformat(start_str).replace(tzinfo=timezone.utc)
        end = datetime.fromisoformat(end_str).replace(tzinfo=timezone.utc) + timedelta(days=1)
        return start, end
    except Exception:
        return None


async def extract_comparison_periods(
    question: str,
) -> Optional[Tuple[Tuple[str, datetime, datetime], Tuple[str, datetime, datetime]]]:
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
        client = _fast_client()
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
            return datetime.fromisoformat(date_str).replace(tzinfo=timezone.utc)

        return (
            (label_a, parse(start_a), parse(end_a) + timedelta(days=1)),
            (label_b, parse(start_b), parse(end_b) + timedelta(days=1)),
        )
    except Exception:
        return None


def merge_search_results(results_list: List[SearchResults]) -> SearchResults:
    edges_by_uuid = {}
    nodes_by_uuid = {}
    episodes_by_uuid = {}
    for results in results_list:
        for edge in results.edges:
            edges_by_uuid[edge.uuid] = edge
        for node in results.nodes:
            nodes_by_uuid[node.uuid] = node
        for episode in results.episodes:
            episodes_by_uuid[episode.uuid] = episode
    return SearchResults(
        edges=list(edges_by_uuid.values()),
        nodes=list(nodes_by_uuid.values()),
        episodes=list(episodes_by_uuid.values()),
    )


async def answer_from_general_knowledge(question: str) -> str:
    """Uses the search-enabled model (see LLMConfig.search_model) instead
    of the plain fast model - lets the model itself decide, per question,
    whether answering well actually requires searching the live web
    (current events, prices, anything time-sensitive) versus its own
    trained knowledge being enough (e.g. "what's the capital of France"
    needs no search) - no separate classification step, the model makes
    that call the same way a real agent would. Falls back to the plain
    fast model when FEATURE_WEB_SEARCH_ENABLED is off - see
    wi_data_access.config.FeatureFlags.
    """
    client = _search_client() if get_data_access_settings().feature_flags.web_search_enabled else _fast_client()
    result = await asyncio.to_thread(
        client.complete,
        GENERAL_KNOWLEDGE_SYSTEM_PROMPT,
        question,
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


def _bullet_breakdown_sum(bullets: List[str]) -> Optional[int]:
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
    matches = [_BULLET_TRAILING_COUNT_RE.search(b) for b in bullets]
    if not all(matches):
        return None
    return sum(int(m.group(1)) for m in matches)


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


def _format_structured_answer(raw: str) -> Optional[str]:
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
_GROUNDING_CHECK_STOPWORDS = _SENTENCE_STARTER_WORDS | _DATE_WORDS | {
    "you", "your", "yours", "yourself", "this", "that", "these", "those",
}


def _find_ungrounded_names(answer: str, facts: List[str], entities: List[str],
                            messages: List[str], communities: List[str]) -> List[str]:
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

    candidates: List[str] = []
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

    return [
        c for c in candidates
        if len(c) > 2 and c.lower() not in _GROUNDING_CHECK_STOPWORDS and c.lower() not in pool
    ]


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


async def synthesize_grounded_answer(
    question: str,
    facts: List[str],
    entities: List[str],
    messages: List[str],
    communities: Optional[List[str]] = None,
    comparison_periods: Optional[List[Tuple[str, datetime, datetime]]] = None,
) -> Optional[str]:
    communities = communities or []
    if not facts and not entities and not messages and not communities:
        return None

    sections = []
    if facts:
        numbered = "\n".join(f"{i + 1}. {fact}" for i, fact in enumerate(facts))
        sections.append(f"Facts:\n{numbered}")
    if entities:
        numbered = "\n".join(f"{i + 1}. {entity}" for i, entity in enumerate(entities))
        sections.append(f"Entities:\n{numbered}")
    if messages:
        numbered = "\n".join(f"{i + 1}. {message}" for i, message in enumerate(messages))
        sections.append(f"Messages:\n{numbered}")
    if communities:
        numbered = "\n".join(f"{i + 1}. {community}" for i, community in enumerate(communities))
        sections.append(f"Communities:\n{numbered}")
    prompt = f"Question: {question}\n\n" + "\n\n".join(sections)
    system_prompt = build_synthesize_prompt(comparison_periods=comparison_periods)
    query_settings = get_settings().query
    try:
        client = _default_client()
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
            ungrounded = _find_ungrounded_names(formatted, facts, entities, messages, communities)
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
