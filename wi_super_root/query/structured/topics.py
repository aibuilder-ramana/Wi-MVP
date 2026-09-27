"""Exact, code-computed "what topics has person X talked about" - the
MIRROR IMAGE of people.py's "who talked about topic X". These are
opposite question shapes and must never share one handler: collapsing
them into one "people" domain was a real regression found 2026-09 - for
"What has Zoe Patel emailed me about?", the old code treated "Zoe Patel"
as a TOPIC KEYWORD and searched for anyone whose episode text merely
contained the substrings "Zoe" or "Patel", returning a list of unrelated
people (Deepa Patel, Zoe Adams, Zoe Jones...) instead of Zoe Patel's own
topics.

Also works around a second, separate real extraction gap found while
fixing the above: two of Zoe Patel's own episodes (subjects literally
"Discussion: Career Coaching" and "Discussion: Recruiting") mention ONLY
the Person entity - Graphiti's extraction never created/linked a Topic
node for either, confirmed by reading the episodes' own content directly.
The real Topic nodes for "Career Coaching"/"Recruiting" do exist
elsewhere in the graph, just not connected to these specific episodes.

The PRIMARY fix for this gap is now the topic_links ledger (see
_shared.py's module docstring and topic_link_raw_item_ids) - a dedicated
LLM extraction independent of Graphiti, joined straight to GmailMessage
by sender, the same "trust deterministic fact + narrow LLM call over
Graphiti's broad extraction" fix people.py and events.py already apply.
The MENTIONS-based graph lookup and its own content-substring fallback
below remain as a supplementary source (older data, or any future gap in
topic extraction itself), unioned rather than replaced - this only adds
coverage, never removes a topic a person really did email about.

Each topic also carries a short "detail" snippet (2026-09, golden-suite
finding: a bare topic name list like "Topics: Cooking, Restaurants"
consistently failed grading for not saying anything about what was
actually discussed). Sourced for free from data already fetched - no
extra LLM call: the episode's own content for graph-found topics, or the
email's subject line for topic_links-only topics - matching the
"deterministic fact over an extra paid call" principle used everywhere
else in this module.
"""
import uuid
from typing import Dict, Optional

from sqlalchemy import select

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user
from wi_data_access.models import GmailMessage, IngestionDocument, SourceType, TopicLink
from wi_data_access.storage import get_cold_storage
from wi_data_access.utils.database import db_manager

from ._shared import SOURCE_PREFIX


def _snippet_from_content(content: Optional[str]) -> str:
    if not content:
        return ""
    body = content.split("\n\n", 1)
    body = body[1] if len(body) > 1 else body[0]
    body = " ".join(body.split())
    return body[:200] + ("..." if len(body) > 200 else "")


async def _topic_details_from_topic_links(
    user_id: uuid.UUID, person_name: str, source: str,
) -> Dict[str, str]:
    """Topics from the topic_links ledger for emails sent by this person -
    the PRIMARY source now (see module docstring) - each with a real
    content snippet read back from cold storage (see wi_data_access.storage:
    IngestionDocument never stores content itself, only a content_location
    pointer, precisely so it can be re-read like this), not just the
    subject line - a bare subject like "Discussion: Recruiting" was found
    (2026-09, golden-suite retest) to still read as too thin to satisfy
    "what did they say about X", even though the topic itself was now
    correctly found. Still no LLM call - an S3 read is the same
    "deterministic fact over an extra paid call" tradeoff used everywhere
    else in this module, just against cold storage instead of Postgres.
    Restricted to email since that's where TopicLink.connector_type ==
    "gmail" joins via GmailMessage.sender_name; calendar organizer/attendee
    matching stays on the MENTIONS path below, unchanged.
    """
    if source not in ("email", "any"):
        return {}
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(TopicLink.topic, GmailMessage.subject, IngestionDocument.content_location)
            .join(GmailMessage, GmailMessage.google_message_id == TopicLink.raw_item_id)
            .outerjoin(
                IngestionDocument,
                (IngestionDocument.source_id == GmailMessage.id)
                & (IngestionDocument.source_type == SourceType.GMAIL_MESSAGE.value),
            )
            .where(
                TopicLink.user_id == user_id,
                TopicLink.connector_type == "gmail",
                GmailMessage.sender_name.ilike(person_name),
            )
        )).all()

    storage = get_cold_storage()
    result: Dict[str, str] = {}
    for topic, subject, content_location in rows:
        if topic in result:
            continue
        detail = subject or ""
        if content_location:
            try:
                content = await storage.get_text(content_location)
                detail = _snippet_from_content(content) or detail
            except Exception:
                pass
        if detail:
            result[topic] = detail
    return result


async def compute_topics_for_person(user_id: uuid.UUID, person_name: str, source: str = "any") -> Dict:
    """Finds episodes connected to this specific named person (by
    Graphiti's own Person-node MENTIONS, and by GmailMessage.sender_name
    for the same "extraction sometimes misses it" reason people.py's
    GmailMessage fallback exists), then returns the distinct Topic
    entities mentioned in those same episodes, each with a short detail
    snippet (see module docstring).
    """
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(user_id)
    source_prefix = SOURCE_PREFIX.get(source)
    source_clause = "AND ep.source_description STARTS WITH $source_prefix" if source_prefix else ""

    records, _, _ = await gs._graphiti.driver.execute_query(
        f"""
        MATCH (p:Entity {{group_id: $group_id}}) WHERE 'Person' IN labels(p)
          AND toLower(p.name) = toLower($person_name)
        MATCH (ep:Episodic)-[:MENTIONS]->(p)
        WHERE true {source_clause}
        RETURN DISTINCT ep.uuid AS uuid, ep.content AS content
        """,
        group_id=group_id, person_name=person_name, source_prefix=source_prefix,
    )
    episodes = {r["uuid"]: r["content"] for r in records}

    if source in ("email", "any"):
        async with db_manager.session() as session:
            rows = (await session.execute(
                select(IngestionDocument.graphiti_episode_uuid)
                .join(GmailMessage, IngestionDocument.source_id == GmailMessage.id)
                .where(
                    IngestionDocument.source_type == SourceType.GMAIL_MESSAGE.value,
                    GmailMessage.sender_name.ilike(person_name),
                    IngestionDocument.graphiti_episode_uuid.is_not(None),
                )
            )).scalars().all()
        # This fallback only ever gave us the episode uuid, not its
        # content (found 2026-09: an episode discovered ONLY this way -
        # not via the Person-MENTIONS match above - ended up with no
        # content in `episodes`, so any topic attributed to it got an
        # empty detail snippet even though the topic itself was correct).
        # Fetch content for exactly the uuids this path adds, in one query.
        new_uuids = [epuuid for epuuid in rows if epuuid not in episodes]
        if new_uuids:
            content_records, _, _ = await gs._graphiti.driver.execute_query(
                "UNWIND $uuids AS epuuid MATCH (ep:Episodic {uuid: epuuid}) RETURN ep.uuid AS uuid, ep.content AS content",
                uuids=new_uuids,
            )
            episodes.update({r["uuid"]: r["content"] for r in content_records})
        for epuuid in rows:
            episodes.setdefault(epuuid, None)

    topic_link_details = await _topic_details_from_topic_links(user_id, person_name, source)

    if not episodes:
        if topic_link_details:
            topics = sorted(topic_link_details)
            return {
                "person": person_name, "count": len(topics),
                "topics": [{"topic": t, "detail": topic_link_details[t]} for t in topics],
            }
        return {"person": person_name, "count": 0, "topics": []}

    episode_uuids = list(episodes.keys())
    records, _, _ = await gs._graphiti.driver.execute_query(
        """
        UNWIND $episode_uuids AS epuuid
        MATCH (ep:Episodic {uuid: epuuid})-[:MENTIONS]->(t:Entity {group_id: $group_id})
        WHERE 'Topic' IN labels(t)
        RETURN DISTINCT epuuid AS uuid, t.name AS name
        """,
        group_id=group_id, episode_uuids=episode_uuids,
    )
    topic_detail: Dict[str, str] = {}
    mentioned_episode_uuids = set()
    for r in records:
        mentioned_episode_uuids.add(r["uuid"])
        topic_detail.setdefault(r["name"], _snippet_from_content(episodes.get(r["uuid"])))

    # Fallback for episodes with NO Topic mention at all - a real,
    # confirmed extraction gap (see module docstring): match this user's
    # own known topic names (a closed, real list from the graph, not a
    # guess) against the episode's own content text, the same "trust
    # deterministic text over incomplete LLM extraction" principle
    # people.py's GmailMessage fallback already applies to senders.
    missing = [uid for uid in episode_uuids if uid not in mentioned_episode_uuids and episodes.get(uid)]
    if missing:
        all_topics_records, _, _ = await gs._graphiti.driver.execute_query(
            "MATCH (t:Entity {group_id: $group_id}) WHERE 'Topic' IN labels(t) RETURN DISTINCT t.name AS name",
            group_id=group_id,
        )
        all_topic_names = [r["name"] for r in all_topics_records]
        for uid in missing:
            content_lower = episodes[uid].lower()
            for name in all_topic_names:
                if name.lower() in content_lower:
                    topic_detail.setdefault(name, _snippet_from_content(episodes[uid]))

    for topic, detail in topic_link_details.items():
        topic_detail.setdefault(topic, detail)

    topics = sorted(topic_detail)
    return {
        "person": person_name, "count": len(topics),
        "topics": [{"topic": t, "detail": topic_detail[t]} for t in topics],
    }
