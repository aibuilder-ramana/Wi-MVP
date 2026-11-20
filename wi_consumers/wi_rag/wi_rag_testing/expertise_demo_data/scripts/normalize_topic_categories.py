"""Normalizes every Topic node's `category` property to one fixed,
consistent taxonomy - fixes the bug found via direct graph inspection
(2026-09) where per-episode LLM extraction inconsistently set category
to the topic's own name ("Home Improvement" -> category="Home
Improvement") instead of a real bucket, or left it null.

Two LLM calls, not a hardcoded category list: the first looks at every
real topic name that actually exists and PROPOSES a small, sensible set
of category buckets for them; the second maps each topic to one of those
proposed buckets. Earlier version hardcoded the 12 allowed category names
itself - replaced after feedback that this was exactly the kind of
fixed-list guess the fix was supposed to move away from. Still a
controlled, closed vocabulary once proposed (that's what actually fixes
the original bug - one consistent decision instead of 471 independent
per-episode guesses) - it's the SOURCE of the vocabulary that changed
from "picked by whoever wrote this script" to "derived from the real
data," not the fact that it's closed.
"""
import asyncio
import json
import uuid

from llm_gateway.clients import build_client

from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings
from wi_rag.graph import get_graph_service
from wi_rag.graph.service import group_id_for_user

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")

_PROPOSE_TAXONOMY_PROMPT = (
    "You will get a JSON list of real topic names from a personal-data "
    "knowledge graph (things a user's emails/calendar events are about). "
    "Propose a small set of general category buckets that could sensibly "
    "group ALL of them - aim for roughly 8-15 categories, broad enough "
    "that most topics fit one clearly, but not so broad that it's "
    "meaningless (e.g. not everything under one 'general' bucket).\n\n"
    "Respond with a single JSON object, no markdown fences, no commentary:\n"
    '{"categories": ["category_one", "category_two", ...]}\n'
    "Use short, lowercase, underscore-separated names (e.g. "
    '"daily_life", not "Daily Life").'
)

_ASSIGN_CATEGORY_PROMPT_TEMPLATE = (
    "You categorize topic names into a FIXED set of buckets, for a "
    "personal-data knowledge graph. You will get a JSON list of topic "
    "names. For EACH one, pick exactly one category from this list: "
    "{categories}.\n\n"
    "Never invent a category outside this list, and never just repeat "
    "the topic name itself as its category. Judge by what the topic is "
    "really about, using the other topics in the list as context for "
    "consistency (e.g. if 'Air Travel' and 'Road Trips' are both in the "
    "list, both should get the same category if they mean the same "
    "kind of thing).\n\n"
    'Respond with a single JSON object: {{"Topic Name": "category", ...}} '
    "covering every topic given, no markdown fences, no commentary."
)


async def main():
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)

    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (t:Entity {group_id: $group_id}) WHERE 'Topic' IN labels(t) "
        "RETURN DISTINCT t.name AS name, t.category AS category",
        group_id=group_id,
    )
    topics = [r["name"] for r in records]
    print(f"Found {len(topics)} distinct Topic nodes.")
    for r in records:
        print(f"  {r['name']!r} currently -> {r['category']!r}")

    cfg = get_settings().llm
    client = build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=LLMUsage(Feature.INTERNAL_SCRIPT))

    propose_result = await asyncio.to_thread(
        client.complete, _PROPOSE_TAXONOMY_PROMPT, json.dumps(topics), 500,
        {"type": "json_object"}, 0.0,
    )
    allowed_categories = json.loads(propose_result.strip())["categories"]
    print(f"\nLLM-proposed taxonomy ({len(allowed_categories)} categories): {allowed_categories}")

    assign_prompt = _ASSIGN_CATEGORY_PROMPT_TEMPLATE.format(categories=", ".join(allowed_categories))
    result = await asyncio.to_thread(
        client.complete, assign_prompt, json.dumps(topics), 2000, {"type": "json_object"}, 0.0,
    )
    mapping = json.loads(result.strip())

    invalid = {name: cat for name, cat in mapping.items() if cat not in allowed_categories}
    if invalid:
        print(f"\nWARNING: {len(invalid)} invalid category value(s) returned, skipping those: {invalid}")
        mapping = {k: v for k, v in mapping.items() if v in allowed_categories}

    print(f"\nApplying {len(mapping)} category updates...")
    for name, category in mapping.items():
        await gs._graphiti.driver.execute_query(
            "MATCH (t:Entity {group_id: $group_id, name: $name}) WHERE 'Topic' IN labels(t) "
            "SET t.category = $category",
            group_id=group_id, name=name, category=category,
        )
        print(f"  {name!r} -> {category!r}")

    await gs.close()
    print("\nDone.")


asyncio.run(main())
