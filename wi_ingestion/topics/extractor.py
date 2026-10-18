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
from typing import List, Optional

from llm_gateway.clients import build_client

from wi_data_access.config import get_settings
from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user

logger = logging.getLogger("wi_ingestion")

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
_category_cache: dict = {"categories": [], "fetched_at": 0.0}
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
# (wi_answer_query/wi_rag_testing/expertise_demo_data/scripts/) for where that consistency judgment now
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


async def _known_categories(user_id: uuid.UUID) -> List[str]:
    now = time.monotonic()
    if now - _category_cache["fetched_at"] < _CACHE_TTL_SECONDS and _category_cache["categories"]:
        return _category_cache["categories"]

    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(user_id)
    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (t:Entity {group_id: $group_id}) WHERE 'Topic' IN labels(t) AND t.category IS NOT NULL "
        "RETURN DISTINCT t.category AS category",
        group_id=group_id,
    )
    categories = sorted({r["category"] for r in records if r["category"]})
    _category_cache["categories"] = categories
    _category_cache["fetched_at"] = now
    return categories


async def extract_topics(user_id: uuid.UUID, content: str) -> List[ExtractedTopic]:
    """Best-effort - returns an empty list on any failure or genuine
    absence of an identifiable topic. Never raises.
    """
    try:
        categories = await _known_categories(user_id)
        if not categories:
            return []

        cfg = get_settings().llm
        client = build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url)
        system_prompt = _SYSTEM_PROMPT_TEMPLATE.format(categories=", ".join(categories))
        result = await asyncio.to_thread(
            client.complete, system_prompt, content, 300, {"type": "json_object"}, 0.0,
        )
        data = json.loads(result.strip())
        raw_topics = data.get("topics") or []

        extracted: List[ExtractedTopic] = []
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
