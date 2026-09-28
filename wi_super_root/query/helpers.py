"""Low-level helpers - one LLM/graph call each, no pipeline awareness.
Steps (see steps/) call these; the steps are what know the order and the
short-circuiting.
"""
import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

from graphiti_core.search.search_config import SearchResults
from llm_gateway.clients import LLMClient, build_client
from wi_data_access.graphiti.ontology import ENTITY_TYPES

from ..config import get_settings
from ..prompts import (
    build_classify_structured_intent_prompt,
    CLASSIFY_SYSTEM_PROMPT,
    EXTRACT_TOPIC_SYSTEM_PROMPT,
    GENERAL_KNOWLEDGE_SYSTEM_PROMPT,
    NOT_FOUND_SENTINEL,
    build_extract_date_range_prompt,
    build_extract_entity_types_prompt,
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


def _capitalized_candidates(question: str) -> List[str]:
    return [
        word for word in _CAPITALIZED_WORD_RE.findall(question)
        if word[0].isupper() and word.lower() not in _SENTENCE_STARTER_WORDS
    ]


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


async def classify_structured_intent(user_id, question: str) -> Optional[dict]:
    """Does this question need a code-computed count/sum/comparison/
    existence check/enumeration, rather than an LLM reading a fact list?
    Returns the parsed plan dict, or None on any failure/no-match (falls
    through to the normal free-text pipeline exactly as before this
    existed - this call can only ever ADD a safer path, never remove the
    existing one).
    """
    try:
        from .structured._shared import known_categories_with_examples

        categories = await known_categories_with_examples(user_id)
        client = _fast_client()
        query_settings = get_settings().query
        result = await asyncio.to_thread(
            client.complete,
            build_classify_structured_intent_prompt(categories),
            question,
            query_settings.classify_structured_max_tokens,
            {"type": "json_object"},
            query_settings.llm_temperature,
        )
        data = json.loads(result.strip())
        if not isinstance(data, dict) or not data.get("domain"):
            return None

        # Code-level cross-check, not another prompt tweak to hope works:
        # if a "topic_keywords" entry is itself, verbatim, the name of a
        # real category, promote it - found 2026-09 that the classifier
        # sometimes put an EXACT category name (e.g. "technology") into
        # topic_keywords anyway despite explicit prompt instructions not
        # to, silently narrowing a broad-category count down to a literal
        # text-substring search and undercounting badly (42 real senders
        # found as 13). A case-insensitive exact match against the known,
        # real taxonomy is unambiguous - no LLM judgment call needed here.
        keywords = data.get("topic_keywords") or []
        if keywords and not data.get("category"):
            category_by_lower = {c.lower(): c for c in categories}
            for kw in keywords:
                if kw.lower() in category_by_lower:
                    data["category"] = category_by_lower[kw.lower()]
                    data["topic_keywords"] = [k for k in keywords if k.lower() != kw.lower()]
                    break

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
    """
    senders = result.get("email_senders") or []
    titles = result.get("event_titles") or []
    if not senders and not titles:
        return None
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
    """
    count = result.get("count", 0)
    names = result.get("names") or []
    if count == 0:
        return None
    return f"{count} people found.\n• {', '.join(names)}"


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
    """
    count = result.get("count", 0)
    titles = result.get("titles") or []
    if count == 0:
        return None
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
    client = _fast_client()
    result = await asyncio.to_thread(
        client.complete,
        GENERAL_KNOWLEDGE_SYSTEM_PROMPT,
        question,
        get_settings().query.general_knowledge_max_tokens,
    )
    return result.strip() or NOT_FOUND_MESSAGE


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

    lines = [headline]
    for bullet in data.get("bullets") or []:
        bullet = str(bullet).strip()
        if bullet:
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
_GROUNDING_CHECK_STOPWORDS = _SENTENCE_STARTER_WORDS | {
    "you", "your", "yours", "yourself", "this", "that", "these", "those",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "january", "february", "march", "april", "june", "july", "august",
    "september", "october", "november", "december",
    "today", "tomorrow", "yesterday",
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
    """
    pool = " ".join(facts + entities + messages + communities).lower()
    # _CAPITALIZED_WORD_RE (despite the name) matches ANY alphabetic word -
    # _capitalized_candidates() adds the isupper() filter itself for its
    # own (keyword-extraction) purpose, which this function must do too:
    # without it, every ordinary lowercase word in the answer ("spent",
    # "money") gets checked as if it were a name, since it won't appear
    # verbatim in a short fact string either - a real bug caught by this
    # module's own tests, not a hypothetical.
    candidates = [w for w in _CAPITALIZED_WORD_RE.findall(answer) if w[0].isupper()]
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
    system_prompt = build_synthesize_prompt()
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
