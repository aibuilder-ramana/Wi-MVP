"""Shared primitives for every structured (code-computed, not LLM-guessed)
query handler - episode matching by topic keyword OR normalized category,
identity-key dedup, and the account owner's own email lookup. Factored
out once a second and third handler (events, cross_type) needed the same
"find episodes connected to this topic/category" logic that people.py
already had - keeping one copy instead of three prevents them drifting
apart on the same bug the way the per-domain approach did before this
generalization (2026-09).
"""
import uuid
from typing import Dict, List, Optional, Union

from sqlalchemy import or_, select

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user
from wi_data_access.models import GoogleConnection, TopicLink
from wi_data_access.utils.database import db_manager

# source_description is set at ingestion as f"{connector_type} via Wi
# ingestion" (see wi_ingestion/sync/ingest/steps/step05_push_to_graph.py)
# - "email" here means real connector_type "gmail".
SOURCE_PREFIX = {"email": "gmail", "calendar": "calendar"}

# A question can name two closely-related categories at once ("career or
# work") - the classifier's "category" field accepts either a single name
# or a list for exactly this (see prompts.build_classify_structured_intent_prompt),
# found necessary 2026-09 after "career or work" could only ever resolve
# to one of the two, silently dropping the other and undercounting badly.
CategoryArg = Optional[Union[str, List[str]]]


def _category_list(category: CategoryArg) -> List[str]:
    if not category:
        return []
    return [category] if isinstance(category, str) else list(category)


async def own_emails(user_id: uuid.UUID) -> set:
    """The account owner's own connected Google email(s), looked up per
    call rather than hardcoded - a user can have more than one connection,
    and whichever address is "self" is data, not a constant."""
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(GoogleConnection.google_email).where(GoogleConnection.user_id == user_id)
        )).scalars().all()
    return {email.lower() for email in rows}


def identity_key(email: Optional[str], name: str) -> str:
    return f"email:{email.lower()}" if email else f"name:{name.lower()}"


async def known_categories(user_id: uuid.UUID) -> List[str]:
    """The category taxonomy currently in use, read live off the graph -
    not a hardcoded list (see expertise_demo_data/scripts/
    normalize_topic_categories.py, which derives these from real topic
    names via an LLM call, not a fixed set someone wrote). Lets the
    structured-intent classifier's prompt name real, current categories
    without this module needing to know or duplicate that taxonomy.
    """
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(user_id)
    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (t:Entity {group_id: $group_id}) WHERE 'Topic' IN labels(t) AND t.category IS NOT NULL "
        "RETURN DISTINCT t.category AS category",
        group_id=group_id,
    )
    return sorted({r["category"] for r in records if r["category"]})


async def known_topic_names(user_id: uuid.UUID) -> set:
    """Every real, distinct topic name this user's TopicLink ledger
    actually has - the ledger, not the graph's own Topic nodes, since
    those two can genuinely disagree (see people.py's _people_for_topic,
    which stopped trusting the graph's Topic.category for exactly this
    reason). Deliberately uncapped, unlike known_categories_with_examples'
    max_examples=4 - this is used as a safety check ("is this keyword
    ALREADY a real, specific topic, so it must never be promoted to its
    parent category" - see helpers.py's classify_structured_intent), and
    a 4-example cap would silently miss the 5th+ real topic under any
    category with more than that, defeating the check it exists for.
    """
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(TopicLink.topic).where(TopicLink.user_id == user_id).distinct()
        )).scalars().all()
    return set(rows)


async def known_categories_with_examples(user_id: uuid.UUID, max_examples: int = 4) -> Dict[str, List[str]]:
    """Same taxonomy as known_categories, but each with a few real example
    topic names - a bare category slug like "daily_life" gives the
    classifier nothing to pattern-match a differently-worded question
    against (found 2026-09: "everyday life admin (cars, pets, events)"
    matched no category at all and fell back to three disconnected
    keywords). Seeing real examples like "Pet Care"/"Event Planning" under
    it lets the classifier recognize the same real category even when the
    question describes it in its own words instead of naming it.
    """
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(user_id)
    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (t:Entity {group_id: $group_id}) WHERE 'Topic' IN labels(t) AND t.category IS NOT NULL "
        "RETURN t.category AS category, t.name AS name",
        group_id=group_id,
    )
    by_category: Dict[str, List[str]] = {}
    for r in records:
        names = by_category.setdefault(r["category"], [])
        if r["name"] and r["name"] not in names and len(names) < max_examples:
            names.append(r["name"])
    return dict(sorted(by_category.items()))


async def matching_episodes(
    user_id: uuid.UUID,
    keywords: List[str],
    category: CategoryArg,
    source: str,
) -> List[dict]:
    """Episodes connected to a topic - by keyword substring match (a
    specific named topic like "Golf"/"Childcare") and/or by the topic's
    normalized category (a broad bucket like "travel"/"health").

    Using category via the graph's own Topic.category property, not text
    substring matching, is what fixes a real bug found 2026-09: "travel"
    happened to work by substring because every travel topic is literally
    named "___ Travel" - "health" did not, because topics like
    "Nutrition"/"Pediatrics" don't contain the word "health" at all. The
    category path matches on the actual (now-normalized) graph property
    instead of hoping the category word appears in the text.
    """
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(user_id)
    source_prefix = SOURCE_PREFIX.get(source)
    source_clause = "AND ep.source_description STARTS WITH $source_prefix" if source_prefix else ""

    episodes_by_uuid: Dict[str, dict] = {}

    for keyword in keywords:
        records, _, _ = await gs._graphiti.driver.execute_query(
            f"""
            MATCH (ep:Episodic {{group_id: $group_id}})
            WHERE (toLower(ep.content) CONTAINS toLower($keyword)
               OR toLower(ep.name) CONTAINS toLower($keyword))
               {source_clause}
            RETURN DISTINCT ep.uuid AS uuid, ep.content AS content, ep.name AS name
            """,
            group_id=group_id, keyword=keyword, source_prefix=source_prefix,
        )
        for r in records:
            episodes_by_uuid[r["uuid"]] = dict(r)

    categories = _category_list(category)
    if categories:
        records, _, _ = await gs._graphiti.driver.execute_query(
            f"""
            MATCH (ep:Episodic {{group_id: $group_id}})-[:MENTIONS]->(t:Entity {{group_id: $group_id}})
            WHERE 'Topic' IN labels(t) AND t.category IN $categories
               {source_clause}
            RETURN DISTINCT ep.uuid AS uuid, ep.content AS content, ep.name AS name
            """,
            group_id=group_id, categories=categories, source_prefix=source_prefix,
        )
        for r in records:
            episodes_by_uuid[r["uuid"]] = dict(r)

    return list(episodes_by_uuid.values())


async def topic_link_raw_item_ids(
    user_id: uuid.UUID, keywords: List[str], category: CategoryArg,
) -> Dict[str, List[str]]:
    """{"gmail": [raw_item_id, ...], "calendar": [...]} from the
    topic_links ledger (see wi_data_access/models/topic_link.py) - a
    dedicated, code-controlled table, not Graphiti's graph extraction.

    Added 2026-09 after confirming (direct graph inspection) that
    Graphiti's Topic-entity extraction is genuinely incomplete: two real
    emails whose subject literally read "Discussion: Recruiting"/
    "Discussion: Career Coaching" mentioned only the sender, no Topic
    entity at all, and category-count queries recovered barely a third of
    real senders relying on the graph alone. This is the PRIMARY signal
    for aggregation now - matching_episodes (graph-based) remains a
    supplementary source for items not yet covered by this ledger (older
    data before this table existed, until backfilled).
    """
    categories = _category_list(category)
    if not keywords and not categories:
        return {"gmail": [], "calendar": []}
    # Exact (case-insensitive) match, not a substring search - the topic
    # extractor's own design principle is that the same real topic always
    # gets the same canonical name, so an exact match should never miss a
    # real one. A substring match here previously matched "Artificial
    # Intelligence" against the unrelated, more specific topic "Artificial
    # Intelligence Investments" (a real financial newsletter's own topic
    # tag), silently pulling its sender into every "who emailed about AI"
    # count - a plain string-matching bug, not a classification miss.
    conditions = [TopicLink.topic.ilike(kw) for kw in keywords]
    if categories:
        conditions.append(TopicLink.category.in_(categories))

    async with db_manager.session() as session:
        rows = (await session.execute(
            select(TopicLink.raw_item_id, TopicLink.connector_type)
            .where(TopicLink.user_id == user_id, or_(*conditions))
        )).all()

    result: Dict[str, List[str]] = {"gmail": [], "calendar": []}
    for raw_item_id, connector_type in rows:
        result.setdefault(connector_type, []).append(raw_item_id)
    return result


async def people_mentioned_in_episodes(user_id: uuid.UUID, episode_uuids: List[str]) -> Dict[str, str]:
    """{identity_key: name} for every distinct Person Graphiti's own
    extraction linked to these episodes via MENTIONS - excludes any
    entity whose "name" is actually just the user's own raw email
    address (a mis-resolved self-reference)."""
    if not episode_uuids:
        return {}
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(user_id)
    records, _, _ = await gs._graphiti.driver.execute_query(
        """
        UNWIND $episode_uuids AS epuuid
        MATCH (ep:Episodic {uuid: epuuid})-[:MENTIONS]->(p:Entity {group_id: $group_id})
        WHERE 'Person' IN labels(p) AND NOT p.name CONTAINS '@'
        RETURN DISTINCT p.name AS name, p.email AS email
        """,
        group_id=group_id, episode_uuids=episode_uuids,
    )
    result: Dict[str, str] = {}
    for r in records:
        result[identity_key(r["email"], r["name"])] = r["name"]
    return result
