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
    _category_list,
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

    # matching_episodes' own category branch queries the GRAPH's Topic.
    # category property, which is Graphiti's OWN extraction - a second,
    # independent judgment that can disagree with the topic_links ledger
    # above (the one actually validated at write time - see topics/
    # extractor.py). Passing None here, not `category`, keeps this
    # supplementary signal to keywords only - found live 2026-09: an
    # Enron-style email merely CAUTIONING "hold off on any international
    # travel" (an immigration-case email, real category legal_matters)
    # got its own graph Topic node mis-tagged category="travel", which
    # then surfaced its sender under BOTH "travel" and "finance" with no
    # keyword involved at all, turning a verified 0-person intersection
    # into a false 1. The ledger above is the proven-correct source for
    # category; this call only exists to add keyword-matched recall on
    # top of it, never a second, lower-precision vote on category.
    episodes = await matching_episodes(user_id, keywords, None, source)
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
    exclude_keywords: List[str] = None,
    exclude_category: CategoryArg = None,
) -> Dict:
    """Returns the exact distinct count and full name list of people
    connected to the given topic keyword(s) and/or category - the
    intersection across all keywords if `intersection` is true (e.g.
    "who discussed both X and Y"), otherwise the union. `category` uses
    the graph's normalized Topic.category property (see _shared.
    matching_episodes for why that's a real fix over text substring
    matching, not just an alternative). `source` restricts to "email" or
    "calendar" episodes only, or "any" (default) for either.

    exclude_keywords/exclude_category: a set DIFFERENCE, not another
    criterion to AND/OR in - "who emailed about home improvement but
    never about finance" means home_improvement minus finance, not an
    intersection of the two (that's 0 whenever the excluded category has
    ANY overlap at all, which found live 2026-09: a real ~33-person
    answer came back as 0, because there was no code path for "exclude"
    at all and the question silently fell through to free-text, or got
    misread as an intersection). Computed independently of the
    include-side `intersection` flag, which only ever governs the
    INCLUDED keywords/category against each other.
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
    category_names = _category_list(category)
    if intersection and len(category_names) > 1:
        # "who emailed about both finance and travel" - the classifier
        # puts both names in ONE category list (see CategoryArg), which
        # normally means "any of these" as a single OR-group (e.g. two
        # synonyms for the same area, like "career or work"). But when the
        # question itself asked for an intersection, each name here is a
        # SEPARATE criterion to AND together, not one OR-group - found
        # 2026-09: "who emailed about both finance and travel" returned
        # 85 people, exactly 43+42, i.e. the plain union of the two
        # categories, because len(criteria) stayed 1 and the code below
        # never even reached the intersection branch.
        criteria.extend(([], [name]) for name in category_names)
    elif category:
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

    if exclude_keywords or exclude_category:
        excluded = await _people_for_topic(user_id, exclude_keywords or [], exclude_category, source)
        excluded_names = set(excluded.values())
        names = [n for n in names if n not in excluded_names]

    return {"count": len(names), "names": names}


async def compute_frequency_result(
    user_id: uuid.UUID, keywords: List[str], category: CategoryArg, source: str, top_n: int = 5,
) -> Dict:
    """Who emailed the MOST/FEWEST times about X - a per-sender COUNT and
    ranking, not compute_people_result's existence-only list (which
    treats someone who emailed once and someone who emailed fifty times
    identically - both just "in the list"). Found live 2026-09: "who has
    emailed me the most times about personal finance" got answered with
    a plain, unordered subset of senders from the existence-only path -
    looks like a normal, confident answer, but no counting or ranking
    ever happened, so it doesn't actually answer "the most."

    Counts raw_item_ids (real emails, from the TopicLink ledger - the
    same authoritative source compute_people_result's primary path
    already trusts) per sender, grouped by identity_key so the same real
    person's emails aren't split across two counts just because one
    lookup had an email and another didn't.
    """
    raw_ids = (await topic_link_raw_item_ids(user_id, keywords, category))["gmail"]
    if not raw_ids:
        return {"ranked": []}

    excluded = await own_emails(user_id)
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(GmailMessage.sender_email, GmailMessage.sender_name)
            .where(GmailMessage.google_message_id.in_(raw_ids))
        )).all()

    counts: Dict[str, int] = {}
    display_name: Dict[str, str] = {}
    for sender_email, sender_name in rows:
        if not sender_email or sender_email.lower() in excluded:
            continue
        key = identity_key(sender_email, sender_name or sender_email)
        counts[key] = counts.get(key, 0) + 1
        display_name[key] = sender_name or sender_email

    if not counts:
        return {"ranked": []}
    ranked_keys = sorted(counts, key=lambda k: (-counts[k], display_name[k]))[:top_n]
    return {"ranked": [{"name": display_name[k], "count": counts[k]} for k in ranked_keys]}


async def compute_category_comparison_result(
    user_id: uuid.UUID, categories: List[str],
) -> Dict:
    """"Do I get more emails about X or about Y" - an exact email COUNT
    per named category, computed from the same topic_links ledger
    compute_people_result already trusts for category aggregation, not
    an LLM comparing two numbers it's also guessing.

    Found live 2026-09 (real-data test): with no structured domain for
    this question shape, it fell through to free-text retrieval/
    synthesis, which only ever saw a small semantic-similarity slice of
    the real data (not every email in either category) and then stated
    two DIFFERENT, mutually-contradicting counts for the same category in
    the same answer (a headline vs. its own bullet point) - confidently
    wrong by construction, not just inconsistent, since the real category
    sizes are far larger (over 40 people each) than anything a handful of
    semantically-ranked passages could add up to.

    Counts distinct EMAILS (raw_item_ids), not distinct senders -
    "how many emails about X" is a different question from "how many
    people emailed about X" (compute_people_result), even though both
    read the same ledger.
    """
    counts: Dict[str, int] = {}
    for category in categories:
        raw_ids = await topic_link_raw_item_ids(user_id, [], category)
        counts[category] = len(set(raw_ids["gmail"]) | set(raw_ids["calendar"]))
    return {"category_counts": counts}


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
