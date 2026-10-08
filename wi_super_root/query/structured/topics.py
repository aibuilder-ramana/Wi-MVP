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
from typing import Dict, List, Optional, Tuple

from sqlalchemy import select

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user
from wi_data_access.models import CalendarEvent, GmailMessage, IngestionDocument, SourceType, TopicLink
from wi_data_access.storage import get_cold_storage
from wi_data_access.utils.database import db_manager

from ._shared import CategoryArg, SOURCE_PREFIX, _category_list


def _snippet_from_content(content: Optional[str]) -> str:
    if not content:
        return ""
    body = content.split("\n\n", 1)
    body = body[1] if len(body) > 1 else body[0]
    body = " ".join(body.split())
    return body[:200] + ("..." if len(body) > 200 else "")


def _source_label(source_description: Optional[str]) -> str:
    """Human label from Episodic.source_description (set at ingestion as
    f"{connector_type} via Wi ingestion" - see _shared.py's SOURCE_PREFIX
    comment). Used to attribute a topic's detail snippet to where it came
    from once a topic has more than one, so a cross-source disagreement
    (e.g. an email and a calendar event giving different details for the
    same topic) is visible instead of silently collapsed to whichever
    episode happened to be seen first (see _merge_detail below)."""
    if not source_description:
        return ""
    if source_description.startswith("gmail"):
        return "Email"
    if source_description.startswith("calendar"):
        return "Calendar"
    return source_description.split(" ", 1)[0].capitalize()


def _merge_detail(entries: List[Tuple[str, str]], label: str, snippet: str) -> None:
    """Appends (label, snippet) unless an entry with the exact same
    snippet text is already present - keeps genuinely distinct per-source
    details (even conflicting ones) instead of the old setdefault's
    first-one-wins behavior, without piling up duplicate near-identical
    entries when multiple episodes just repeat the same content."""
    if not snippet or any(existing_snippet == snippet for _, existing_snippet in entries):
        return
    entries.append((label, snippet))


def _format_detail(entries: List[Tuple[str, str]]) -> str:
    if not entries:
        return ""
    if len(entries) == 1:
        return entries[0][1]
    return " | ".join(f"[{label}] {snippet}" if label else snippet for label, snippet in entries)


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


async def _topic_details_from_calendar_topic_links(
    user_id: uuid.UUID, person_name: str, source: str,
) -> Dict[str, str]:
    """Calendar-side counterpart to _topic_details_from_topic_links above.

    ExtractTopics (wi_ingestion/sync/ingest/steps/step01c_extract_topics.py)
    already runs for calendar episodes just as much as email ones, writing
    TopicLink rows with connector_type="calendar" - the ledger itself was
    never email-only. What WAS email-only (found 2026-10, tracing why a
    deliberately-conflicting email/calendar probe showed no calendar-side
    detail at all) is this QUERY function's sibling above, which only ever
    joined TopicLink to GmailMessage - a calendar event has no GmailMessage
    row to join through, so its real, already-extracted topics were
    silently invisible to compute_topics_for_person regardless of the
    "missing episode" MENTIONS fallback (which also can't help: a calendar
    event's own content is structured metadata - "Meeting: X\\nOrganizer:
    ...\\nAttendees: ...\\nStart: ..." - essentially never containing a
    topic name as literal text for that fallback to match against).

    Joins TopicLink to CalendarEvent via google_event_id (TopicLink's
    raw_item_id for a calendar row - see step01c's `source_id` passthrough
    from the calendar processor, which sets it from the event's own
    google_event_id). Matches this person by organizer email OR by name in
    the attendees JSONB list (CalendarEvent has no attendee NAME column of
    its own to filter by in SQL, only the raw per-attendee dicts) - an
    attendee with no name recorded at all simply can't be matched by name
    here, same "best effort, not a guess" limit the email-side TopicLink
    join accepts for its own matching.
    """
    if source not in ("calendar", "any"):
        return {}
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(
                TopicLink.topic, CalendarEvent.title, CalendarEvent.organizer_email,
                CalendarEvent.attendees, IngestionDocument.content_location,
            )
            .join(CalendarEvent, CalendarEvent.google_event_id == TopicLink.raw_item_id)
            .outerjoin(
                IngestionDocument,
                (IngestionDocument.source_id == CalendarEvent.id)
                & (IngestionDocument.source_type == SourceType.CALENDAR_EVENT.value),
            )
            .where(
                TopicLink.user_id == user_id,
                TopicLink.connector_type == "calendar",
                CalendarEvent.user_id == user_id,
            )
        )).all()

    storage = get_cold_storage()
    person_lower = person_name.lower()
    result: Dict[str, str] = {}
    for topic, title, organizer_email, attendees, content_location in rows:
        attendee_names = {
            a.get("name", "").lower() for a in (attendees or []) if isinstance(a, dict) and a.get("name")
        }
        is_organizer = bool(organizer_email) and person_lower in organizer_email.lower()
        if not is_organizer and person_lower not in attendee_names:
            continue
        if topic in result:
            continue
        detail = title or ""
        if content_location:
            try:
                content = await storage.get_text(content_location)
                detail = _snippet_from_content(content) or detail
            except Exception:
                pass
        if detail:
            result[topic] = detail
    return result


async def _topic_categories_from_topic_links(user_id: uuid.UUID, person_name: str) -> Dict[str, str]:
    """topic -> category for this person's own TopicLink rows - the
    ledger's OWN category column, already validated at write time (see
    topics/extractor.py), not the graph's Topic.category property. Needed
    because a topic can exist ONLY in this ledger with no corresponding
    Neo4j Topic node at all (found live 2026-09, debugging
    compute_person_topic_result: 3 of Jordan Blake's 4 real topics -
    "Budgeting", "Car Loan Refinancing", "Mortgage Refinance" - had no
    graph node whatsoever; only "refinancing", a stray Graphiti-only
    duplicate, existed as a node, and even that one had category=None).
    Querying the graph alone for category silently missed every
    ledger-only topic, which is most of them.
    """
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(TopicLink.topic, TopicLink.category)
            .join(GmailMessage, GmailMessage.google_message_id == TopicLink.raw_item_id)
            .where(
                TopicLink.user_id == user_id,
                TopicLink.connector_type == "gmail",
                GmailMessage.sender_name.ilike(person_name),
            )
        )).all()
    return {topic: category for topic, category in rows if category}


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
        RETURN DISTINCT ep.uuid AS uuid, ep.content AS content, ep.source_description AS source_description
        """,
        group_id=group_id, person_name=person_name, source_prefix=source_prefix,
    )
    episodes = {r["uuid"]: r["content"] for r in records}
    episode_source = {r["uuid"]: _source_label(r["source_description"]) for r in records}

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
                "UNWIND $uuids AS epuuid MATCH (ep:Episodic {uuid: epuuid}) "
                "RETURN ep.uuid AS uuid, ep.content AS content, ep.source_description AS source_description",
                uuids=new_uuids,
            )
            episodes.update({r["uuid"]: r["content"] for r in content_records})
            episode_source.update({r["uuid"]: _source_label(r["source_description"]) for r in content_records})
        for epuuid in rows:
            episodes.setdefault(epuuid, None)
            # This fallback only ever joins through GmailMessage (see the
            # query above), so any uuid reaching here with no source label
            # yet is known to be email - not a guess.
            episode_source.setdefault(epuuid, "Email")

    topic_link_details = await _topic_details_from_topic_links(user_id, person_name, source)
    calendar_topic_link_details = await _topic_details_from_calendar_topic_links(user_id, person_name, source)

    if not episodes:
        if topic_link_details or calendar_topic_link_details:
            combined: Dict[str, List[Tuple[str, str]]] = {}
            for topic, detail in topic_link_details.items():
                _merge_detail(combined.setdefault(topic, []), "Email", detail)
            for topic, detail in calendar_topic_link_details.items():
                _merge_detail(combined.setdefault(topic, []), "Calendar", detail)
            topics = sorted(combined)
            return {
                "person": person_name, "count": len(topics),
                "topics": [{"topic": t, "detail": _format_detail(combined[t])} for t in topics],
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
    topic_detail: Dict[str, List[Tuple[str, str]]] = {}
    mentioned_episode_uuids = set()
    for r in records:
        mentioned_episode_uuids.add(r["uuid"])
        entries = topic_detail.setdefault(r["name"], [])
        _merge_detail(entries, episode_source.get(r["uuid"], ""), _snippet_from_content(episodes.get(r["uuid"])))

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
                    entries = topic_detail.setdefault(name, [])
                    _merge_detail(entries, episode_source.get(uid, ""), _snippet_from_content(episodes[uid]))

    for topic, detail in topic_link_details.items():
        entries = topic_detail.setdefault(topic, [])
        _merge_detail(entries, "Email", detail)
    for topic, detail in calendar_topic_link_details.items():
        entries = topic_detail.setdefault(topic, [])
        _merge_detail(entries, "Calendar", detail)

    topics = sorted(topic_detail)
    return {
        "person": person_name, "count": len(topics),
        "topics": [{"topic": t, "detail": _format_detail(topic_detail[t])} for t in topics],
    }


async def compute_person_topic_result(
    user_id: uuid.UUID, person_name: str, keywords: List[str], category: CategoryArg, source: str,
) -> Dict:
    """"Did person X ever email me about topic/category Y" - a person
    filter AND a topic filter together, answered as a scoped existence
    check, not either of the two question shapes people.py/this module
    already handle alone.

    Found live 2026-09: "Did Priya Anand ever email me about finance?"
    and "Did Jordan Blake ever email me about finance?" - the classifier
    correctly extracted BOTH person_name and category for both (even
    correctly setting finance_metric="existence"), but domain selection
    was inconsistent (sometimes "people", sometimes "topics_for_person"),
    and NEITHER existing handler combines the two filters: domain="people"
    drops the person_name and returns the WHOLE category's sender list
    (Priya Anand's travel-only emails got no finance content, yet showed
    up anyway, in the full generic list); domain="topics_for_person"
    drops the topic filter and returns the person's ENTIRE topic list
    regardless of whether any of it is actually about Y.

    Reuses compute_topics_for_person's full topic list (already the
    established, correctly-scoped "everything this person talked about"
    answer) and filters it against each topic's real category - not a
    loose text/keyword match against the person's email content, which
    would reintroduce the exact cross-category contamination this
    function exists to avoid, just pointed at one person's content
    instead of the whole category.

    Category comes from the TopicLink ledger first (_topic_categories_
    from_topic_links - the authoritative, already-validated source), the
    graph's own Topic.category only as a fallback for topics the ledger
    doesn't have an entry for. Found live 2026-09 debugging this exact
    function: querying the graph ALONE missed 3 of Jordan Blake's 4 real
    topics entirely, because they only ever existed as TopicLink rows,
    never as Neo4j Topic nodes - a category check that only looks at the
    graph silently treats "no node" the same as "no category," when it
    usually just means the ledger (not Graphiti's own extraction) was
    the one that actually captured this topic.
    """
    person_result = await compute_topics_for_person(user_id, person_name, source=source)
    person_topics = {t["topic"]: t["detail"] for t in person_result.get("topics", [])}

    categories_wanted = {c.lower() for c in _category_list(category)}
    keywords_wanted = {k.lower() for k in keywords}

    matching: Dict[str, str] = {}
    for topic, detail in person_topics.items():
        if topic.lower() in keywords_wanted:
            matching[topic] = detail

    if categories_wanted and person_topics:
        topic_category = {
            topic: cat.lower()
            for topic, cat in (await _topic_categories_from_topic_links(user_id, person_name)).items()
        }
        missing = [t for t in person_topics if t not in topic_category]
        if missing:
            gs = get_graph_service()
            await gs.initialize()
            group_id = group_id_for_user(user_id)
            records, _, _ = await gs._graphiti.driver.execute_query(
                "MATCH (t:Entity {group_id: $group_id}) WHERE 'Topic' IN labels(t) AND t.name IN $names "
                "RETURN t.name AS name, t.category AS category",
                group_id=group_id, names=missing,
            )
            for r in records:
                if r["category"]:
                    topic_category.setdefault(r["name"], r["category"].lower())
        for topic, detail in person_topics.items():
            if topic_category.get(topic) in categories_wanted:
                matching.setdefault(topic, detail)

    return {
        "person": person_name,
        "exists": bool(matching),
        "matching_topics": [{"topic": t, "detail": d} for t, d in matching.items()],
    }
