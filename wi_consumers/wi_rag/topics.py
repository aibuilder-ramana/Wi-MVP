"""LLM-based (not regex, not left to Graphiti's broad extraction)
extraction of the topic(s) an email/calendar item is about, plus which
category each falls under.

Exists because Graphiti's own entity extraction was found (2026-09,
direct graph inspection) to be genuinely incomplete at creating Topic
nodes: two emails with subjects literally "Discussion: Recruiting" and
"Discussion: Career Coaching" mentioned only the sender, no Topic entity
at all, and category-count queries recovered barely a third of real
senders even after the query layer was fixed to use the graph's own
(correctly normalized) Topic.category property - the gap was upstream,
in what Graphiti chose to extract, not in how the query read it. Same
fix shape as the financial-transaction ledger: a narrow, dedicated LLM
call per item, independent of Graphiti's broader multi-entity extraction,
writing to a table this codebase fully controls.
"""
import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import List, Tuple, TypedDict

from sqlalchemy.dialects.postgresql import insert as pg_insert

from llm_gateway.clients import build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings
from wi_common.db.models import TopicLink
from wi_common.db.session import db_manager
from wi_rag.graph import get_graph_service

logger = logging.getLogger("wi_rag.topics")

_SYSTEM_PROMPT_TEMPLATE = (
    "You extract the topic(s) a personal email or calendar item is about. "
    "Most items are about exactly one topic; some genuinely cover two or "
    "three distinct ones - never split one topic into near-duplicates, "
    "and never invent a topic the text doesn't actually discuss.\n\n"
    "For EACH real topic found, give:\n"
    '- "topic": a short, specific name for it, title-cased (e.g. '
    '"Air Travel", "Recruiting", "Home Improvement").\n'
    '- "category": pick exactly one from this fixed list: {categories}\n\n'
    "Respond with a single JSON object, no markdown fences, no commentary:\n"
    '{{"topics": [{{"topic": "...", "category": "..."}}, ...]}}\n'
    'If genuinely no identifiable topic exists, respond {{"topics": []}}.'
)

# Categories change rarely (only when normalize_topic_categories.py is
# re-run) - caching for a few minutes avoids one graph query per item
# during a batch sync without needing to thread a shared value through
# the per-item pipeline context.
class _CategoryCache(TypedDict):
    categories: list[str]
    fetched_at: float  # time.monotonic()


_category_cache: _CategoryCache = {"categories": [], "fetched_at": 0.0}
_CACHE_TTL_SECONDS = 300

# NOTE on topic-name consistency, 2026-10: this extractor used to be
# shown the user's already-known topic names and told to reuse one
# exactly when a new mention was "unmistakably" the same real subject -
# removed again after confirming, live, that forcing this same/different
# judgment per-episode, under time pressure with only that one episode's
# text to go on, is the riskier failure direction: it correctly fixed
# the fragmentation it was built for (one real "Lisbon offsite" thread
# getting three different names across its own episodes), but also
# nearly merged an unrelated "car registration renewal" into an existing
# "Car Loan Refinancing" topic, and twice snapped a genuinely new
# "Reykjavik offsite" onto a different, wrong existing name instead of
# giving it its own. Every mention now just gets whatever specific name
# honestly fits it, full stop - see normalize_topic_names.py
# (wi_consumers/wi_rag/wi_rag_testing/expertise_demo_data/scripts/) for where that consistency judgment now
# happens instead: a separate, later, lower-stakes batch pass that
# clusters genuinely-matching names into an aliases table (never
# renaming/merging anything), with real content as evidence and multiple
# verification safeguards - the same judgment this extractor used to
# attempt in a single per-episode call, just no longer forced to get it
# right immediately or not at all.


@dataclass
class ExtractedTopic:
    topic: str
    category: str


async def _known_categories(user_id: uuid.UUID) -> list[str]:
    now = time.monotonic()
    if now - _category_cache["fetched_at"] < _CACHE_TTL_SECONDS and _category_cache["categories"]:
        return _category_cache["categories"]

    gs = get_graph_service()
    await gs.initialize()
    categories = await gs.known_topic_categories(user_id)
    _category_cache["categories"] = categories
    _category_cache["fetched_at"] = now
    return categories


async def extract_topics(user_id: uuid.UUID, content: str) -> list[ExtractedTopic]:
    """Best-effort - returns an empty list on any failure or genuine
    absence of an identifiable topic. Never raises.
    """
    try:
        categories = await _known_categories(user_id)
        if not categories:
            return []

        cfg = get_settings().llm
        client = build_client(
            cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=LLMUsage(Feature.RAG_TOPICS, user_id),
        )
        system_prompt = _SYSTEM_PROMPT_TEMPLATE.format(categories=", ".join(categories))
        result = await asyncio.to_thread(
            client.complete, system_prompt, content, 300, {"type": "json_object"}, 0.0,
        )
        data = json.loads(result.strip())
        raw_topics = data.get("topics") or []

        extracted: list[ExtractedTopic] = []
        seen = set()
        for item in raw_topics:
            topic = str(item.get("topic") or "").strip()
            category = str(item.get("category") or "").strip()
            if not topic or category not in categories:
                continue
            key = topic.lower()
            if key in seen:
                continue
            seen.add(key)
            extracted.append(ExtractedTopic(topic=topic, category=category))
        return extracted
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        logger.warning("extract_topics: unparseable or incomplete LLM output")
        return []
    except Exception:
        logger.exception("extract_topics failed")
        return []


async def record_topic_links(  # noqa: PLR0913 - one item's identity plus its topics; tests call it positionally
    user_id: uuid.UUID,
    connection_id: uuid.UUID,
    connector_type: str,
    raw_item_id: str,
    occurred_at: datetime,
    topics: list[tuple[str, str]],
) -> None:
    """Upsert one topic_links row per (topic, category) pair extracted for
    one item - on_conflict_do_nothing on (connection_id, raw_item_id,
    topic) makes a redelivered event safe without duplicating rows.
    """
    async with db_manager.session() as session:
        for topic, category in topics:
            stmt = pg_insert(TopicLink).values(
                user_id=user_id,
                connection_id=connection_id,
                raw_item_id=raw_item_id,
                connector_type=connector_type,
                topic=topic,
                category=category,
                occurred_at=occurred_at,
            ).on_conflict_do_nothing(
                index_elements=["connection_id", "raw_item_id", "topic"],
            )
            await session.execute(stmt)
