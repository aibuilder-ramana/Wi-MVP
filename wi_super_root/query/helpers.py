"""Low-level helpers - one LLM/graph call each, no pipeline awareness.
Steps (see steps/) call these; the steps are what know the order and the
short-circuiting.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

from graphiti_core.search.search_config import SearchResults
from llm_gateway.clients import get_default_client

from ..config import get_settings
from ..prompts import (
    CLASSIFY_SYSTEM_PROMPT,
    EXTRACT_TOPIC_SYSTEM_PROMPT,
    GENERAL_KNOWLEDGE_SYSTEM_PROMPT,
    NOT_FOUND_SENTINEL,
    build_extract_date_range_prompt,
    build_synthesize_prompt,
)

logger = logging.getLogger("wi_super_root")

NOT_FOUND_MESSAGE = (
    "I don't have any information about that yet. Try asking again once "
    "your Gmail/Calendar have synced, or ask something else."
)

UNCLEAR_MESSAGE = "I don't understand the question."

WRITE_ACTION_MESSAGE = "I don't support write actions as of now."


async def classify_message(text: str) -> str:
    try:
        client = get_default_client()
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
        pass
    return "PERSONAL_QUESTION"


async def extract_topic_keywords(question: str) -> List[str]:
    try:
        client = get_default_client()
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


async def extract_date_range(question: str) -> Optional[Tuple[datetime, datetime]]:
    try:
        client = get_default_client()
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
    client = get_default_client()
    result = await asyncio.to_thread(
        client.complete,
        GENERAL_KNOWLEDGE_SYSTEM_PROMPT,
        question,
        get_settings().query.general_knowledge_max_tokens,
    )
    return result.strip() or NOT_FOUND_MESSAGE


async def synthesize_grounded_answer(
    question: str, facts: List[str], entities: List[str], messages: List[str]
) -> Optional[str]:
    if not facts and not entities and not messages:
        return None

    def _raw_dump() -> Optional[str]:
        lines = (
            [f"- {fact}" for fact in facts]
            + [f"- {entity}" for entity in entities]
            + [f"- {message}" for message in messages]
        )
        return "\n".join(lines) if lines else None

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
    prompt = f"Question: {question}\n\n" + "\n\n".join(sections)
    system_prompt = build_synthesize_prompt()
    query_settings = get_settings().query
    try:
        client = get_default_client()
        for _ in range(query_settings.synthesize_max_attempts):
            result = await asyncio.to_thread(
                client.complete,
                system_prompt,
                prompt,
                query_settings.synthesize_max_tokens,
                temperature=query_settings.llm_temperature,
            )
            result = result.strip()
            if result and result.upper() != NOT_FOUND_SENTINEL:
                return result
        return None
    except Exception:
        logger.exception("synthesize_grounded_answer failed, falling back to raw dump")
        return _raw_dump()
