"""Exact, code-computed "how many / who are the people connected to topic
X (or category X)" - replaces asking an LLM to read a long fact list and
count/enumerate names itself, which was found (2026-09, golden-dataset
testing) to reliably fabricate names and miscount once the list ran past
a handful of items ("lost in the middle" - a known LLM failure mode, not
fixable by prompt wording).
"""
import uuid
from typing import Dict, List

from sqlalchemy import select

from wi_data_access.models import GmailMessage, IngestionDocument, SourceType
from wi_data_access.utils.database import db_manager

from ._shared import (
    CategoryArg,
    identity_key,
    matching_episodes,
    own_emails,
    people_mentioned_in_episodes,
    topic_link_raw_item_ids,
)


async def _senders_from_gmail_metadata(episode_uuids: List[str], excluded_emails: set) -> Dict[str, str]:
    """Who actually sent each matching email - looked up from GmailMessage
    (Gmail API metadata, captured deterministically at ingestion time,
    before any LLM ever touches the content), not inferred from text at
    all. Added after finding (2026-09, direct tracing) that Graphiti's
    LLM extraction sometimes just doesn't bother creating a Person node
    for a short, generic-sounding email, undercounting "who emailed me
    about X" by ~15% - even though the sender was never actually
    ambiguous, Gmail told us exactly who it was from the start.
    """
    if not episode_uuids:
        return {}
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(GmailMessage.sender_email, GmailMessage.sender_name)
            .join(IngestionDocument, IngestionDocument.source_id == GmailMessage.id)
            .where(
                IngestionDocument.source_type == SourceType.GMAIL_MESSAGE.value,
                IngestionDocument.graphiti_episode_uuid.in_(episode_uuids),
            )
        )).all()
    result: Dict[str, str] = {}
    for sender_email, sender_name in rows:
        if sender_email and sender_email.lower() not in excluded_emails:
            name = sender_name or sender_email
            result.setdefault(identity_key(sender_email, name), name)
    return result


async def _senders_from_topic_links(
    raw_item_ids: List[str], excluded_emails: set,
) -> Dict[str, str]:
    """Who sent each matching email, per the topic_links ledger's own
    raw_item_id (a Gmail message id), joined straight to GmailMessage -
    the PRIMARY source for category/topic aggregation now (see
    _shared.topic_link_raw_item_ids), independent of whether Graphiti's
    graph extraction ever linked this episode to a Topic node at all.
    """
    if not raw_item_ids:
        return {}
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(GmailMessage.sender_email, GmailMessage.sender_name)
            .where(GmailMessage.google_message_id.in_(raw_item_ids))
        )).all()
    result: Dict[str, str] = {}
    for sender_email, sender_name in rows:
        if sender_email and sender_email.lower() not in excluded_emails:
            name = sender_name or sender_email
            result.setdefault(identity_key(sender_email, name), name)
    return result


async def _people_for_topic(
    user_id: uuid.UUID, keywords: List[str], category: CategoryArg, source: str,
) -> Dict[str, str]:
    excluded = await own_emails(user_id) if source in ("email", "any") else set()

    result: Dict[str, str] = {}
    if source in ("email", "any"):
        topic_link_ids = await topic_link_raw_item_ids(user_id, keywords, category)
        result.update(await _senders_from_topic_links(topic_link_ids["gmail"], excluded))

    episodes = await matching_episodes(user_id, keywords, category, source)
    episode_uuids = [e["uuid"] for e in episodes]
    result.update(await people_mentioned_in_episodes(user_id, episode_uuids))
    if source == "email":
        result.update(await _senders_from_gmail_metadata(episode_uuids, excluded))
    return result


async def compute_people_result(
    user_id: uuid.UUID,
    keywords: List[str],
    intersection: bool,
    source: str = "any",
    category: CategoryArg = None,
) -> Dict:
    """Returns the exact distinct count and full name list of people
    connected to the given topic keyword(s) and/or category - the
    intersection across all keywords if `intersection` is true (e.g.
    "who discussed both X and Y"), otherwise the union. `category` uses
    the graph's normalized Topic.category property (see _shared.
    matching_episodes for why that's a real fix over text substring
    matching, not just an alternative). `source` restricts to "email" or
    "calendar" episodes only, or "any" (default) for either.
    """
    if not keywords and not category:
        return {"count": 0, "names": []}

    # Each keyword is its own criterion to intersect; a category (however
    # many category names it itself covers - see CategoryArg) is ONE more
    # criterion, not split further, since a category list already means
    # "any of these" as a single OR-group, not several AND-criteria on its
    # own. Previously only intersected when len(keywords) > 1, so a
    # classifier plan that put one topic in `keywords` and the other in
    # `category` (e.g. "Interior Design" as a keyword, "travel" as a
    # category, because one read as a specific topic and the other as a
    # broad area) silently fell through to the union branch below instead
    # of actually intersecting the two - found via the golden suite: a
    # true single-person intersection answer came back as 50 people.
    criteria = [(([kw], None)) for kw in keywords]
    if category:
        criteria.append(([], category))

    if intersection and len(criteria) > 1:
        per_criterion = [
            await _people_for_topic(user_id, kws, cat, source) for kws, cat in criteria
        ]
        common_keys = set(per_criterion[0].keys())
        for mapping in per_criterion[1:]:
            common_keys &= set(mapping.keys())
        names = sorted({per_criterion[0][k] for k in common_keys})
    else:
        merged = await _people_for_topic(user_id, keywords, category, source)
        # Dedup by name too, not just by identity_key - the same real
        # person can legitimately end up under two different keys (e.g.
        # found once via a graph MENTIONS match with no email attribute,
        # and again via the GmailMessage lookup which does have one),
        # which would otherwise double-count them despite being the same
        # name (found 2026-09: count of 44 for a set that only actually
        # contained 42 distinct names).
        names = sorted(set(merged.values()))

    return {"count": len(names), "names": names}


async def compute_most_recent_result(
    user_id: uuid.UUID, keywords: List[str], category: CategoryArg, source: str,
) -> Dict:
    """"Who most recently emailed me about X" - the single latest matching
    sender by real send date, not the full list compute_people_result
    gives. A distinct domain from "people": that one lists everyone
    matching a topic; an LLM asked to pick just the latest one out of a
    retrieved fact list has no reliable notion of which retrieved item is
    actually most recent (found via direct testing: it answered with the
    full list instead of the single latest sender).

    Scoped to the topic_links ledger's own email path only, matching that
    ledger's role as the primary aggregation source elsewhere in this
    module - not extended to Graphiti's episode-mention fallback, which
    has no reliable send-date attached to a mention the way a real
    GmailMessage row does.
    """
    excluded = await own_emails(user_id) if source in ("email", "any") else set()
    topic_link_ids = await topic_link_raw_item_ids(user_id, keywords, category)
    if not topic_link_ids["gmail"]:
        return {"found": False}

    async with db_manager.session() as session:
        rows = (await session.execute(
            select(GmailMessage.sender_email, GmailMessage.sender_name, GmailMessage.internal_date)
            .where(GmailMessage.google_message_id.in_(topic_link_ids["gmail"]))
            .order_by(GmailMessage.internal_date.desc())
        )).all()

    for sender_email, sender_name, internal_date in rows:
        if sender_email and sender_email.lower() not in excluded:
            return {
                "found": True,
                "sender": sender_name or sender_email,
                "date": internal_date.isoformat(),
            }
    return {"found": False}
