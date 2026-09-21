"""Low-level helpers - one LLM/graph call each, no pipeline awareness.
Steps (see steps/) call these; the steps are what know the order and the
short-circuiting.
"""
import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

from graphiti_core.search.search_config import SearchResults
from llm_gateway.clients import LLMClient, build_client
from wi_data_access.graphiti.ontology import ENTITY_TYPES

from ..config import get_settings
from ..prompts import (
    CLASSIFY_SYSTEM_PROMPT,
    EXTRACT_TOPIC_SYSTEM_PROMPT,
    GENERAL_KNOWLEDGE_SYSTEM_PROMPT,
    NOT_FOUND_SENTINEL,
    build_extract_date_range_prompt,
    build_extract_entity_types_prompt,
    build_synthesize_prompt,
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


async def extract_topic_keywords(question: str) -> List[str]:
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
        if not result or result.upper() == "NONE":
            return []
        return [keyword.strip() for keyword in result.split(",") if keyword.strip()]
    except Exception:
        return []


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
        logger.warning("synthesize_grounded_answer: non-JSON response", extra={"raw_preview": raw[:200]})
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
                {"type": "json_object"},
                query_settings.llm_temperature,
            )
            result = result.strip()
            if not result:
                continue
            formatted = _format_structured_answer(result)
            if formatted:
                return formatted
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
