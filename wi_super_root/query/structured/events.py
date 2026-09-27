"""Exact, code-computed "how many meetings do I have about topic/category
X" - the same "don't ask an LLM to count a list" fix people.py applies to
counting people, extended to calendar events. This domain was never built
in the first version of the structured-query path (2026-09): only
counting people was covered, so every "how many meetings related to
travel" question was still going through the unreliable free-text LLM
path and getting it wrong - found via the full golden-suite run, not
assumed.
"""
import re
import uuid
from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy import select

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user
from wi_data_access.models import CalendarEvent
from wi_data_access.utils.database import db_manager

from ._shared import SOURCE_PREFIX, CategoryArg, matching_episodes, topic_link_raw_item_ids

# Every calendar episode's content includes this line verbatim (see
# wi_ingestion/processors/calendar.py: f"Start: {start_time}") regardless
# of which processor version wrote it - a real meeting reprocessed after
# this session's calendar-attendee fix keeps the SAME start time even
# though its Attendees line changed, so (title, start_time) is a stable
# identity for "the same real meeting" that doesn't depend on tracking
# Postgres's IngestionDocument.graphiti_episode_uuid pointer, which was
# found (2026-09) to only ever reference whichever episode version was
# processed most recently - unreliable for counting across a reprocess.
_START_TIME_RE = re.compile(r"^Start:\s*(.+)$", re.MULTILINE)


def _normalize_start_time(raw: str) -> str:
    try:
        return datetime.fromisoformat(raw.strip()).isoformat()
    except ValueError:
        return raw.strip()


_EPISODE_NAME_PREFIX = "Calendar Event: "


def _bare_title(name: Optional[str]) -> Optional[str]:
    """Episode names are written as f"Calendar Event: {title}" (see
    wi_ingestion/processors/calendar.py), but CalendarEvent.title (used by
    the topic_links path below) stores the bare title with no prefix - the
    SAME real event otherwise gets two different identity strings
    depending which path found it, double-counting it. Confirmed 2026-09:
    "Health and Wellness review" appeared as both "Calendar Event: Health
    and Wellness review" and "Health and Wellness review" in one count.
    """
    if name and name.startswith(_EPISODE_NAME_PREFIX):
        return name[len(_EPISODE_NAME_PREFIX):]
    return name


def _event_identity_from_episode(episode: dict) -> str:
    match = _START_TIME_RE.search(episode.get("content") or "")
    start_time = _normalize_start_time(match.group(1)) if match else episode["uuid"]
    return f"{_bare_title(episode.get('name'))}|{start_time}"


async def _events_from_topic_links(raw_item_ids: List[str]) -> Dict[str, str]:
    """Events matching the topic/category, per the topic_links ledger's
    own raw_item_id (a Google Calendar event id), joined straight to
    CalendarEvent - the PRIMARY source now, independent of whether
    Graphiti's graph extraction ever linked this episode to a Topic node,
    and independent of the episode-uuid pointer drift found in
    IngestionDocument (see module docstring above).
    """
    if not raw_item_ids:
        return {}
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(CalendarEvent.title, CalendarEvent.start_time)
            .where(CalendarEvent.google_event_id.in_(raw_item_ids))
        )).all()
    result: Dict[str, str] = {}
    for title, start_time in rows:
        key = f"{title}|{start_time.isoformat()}"
        result.setdefault(key, title)
    return result


async def compute_events_result(
    user_id: uuid.UUID, keywords: List[str], category: CategoryArg,
) -> Dict:
    """Counts and lists calendar events (each real, distinct calendar
    entry counted once - a meeting rescheduled/repeated 4 times as 4
    separate calendar entries is 4 events, but the SAME entry that got
    additively re-ingested with corrected attendee formatting, per this
    session's own calendar-processor fix, must not be double-counted just
    because it now has two episode versions with identical content
    otherwise - confirmed 2026-09: reprocessing 100 calendar events
    created a second episode per event, since Graphiti is additive and
    never replaces, which inflated every calendar-topic count by roughly
    2x when counting raw episodes directly.
    """
    by_identity: Dict[str, str] = {}

    topic_link_ids = await topic_link_raw_item_ids(user_id, keywords, category)
    by_identity.update(await _events_from_topic_links(topic_link_ids["calendar"]))

    episodes = await matching_episodes(user_id, keywords, category, source="calendar")
    for e in episodes:
        by_identity.setdefault(_event_identity_from_episode(e), _bare_title(e.get("name")))

    titles = sorted(t for t in by_identity.values() if t)
    return {"count": len(by_identity), "titles": titles}


async def compute_all_events_result(user_id: uuid.UUID) -> Dict:
    """"What's on my calendar" / "any upcoming meetings" - EVERY calendar
    event, no topic/category filter at all. A real, distinct case from
    compute_events_result above: that one requires a topic_keywords or
    category to search by, and correctly returns nothing when a question
    has no topic to filter on - "what are my meetings" has no topic
    because it isn't asking about one, not because nothing matches.

    Also the ONLY reliable path for a demo account's seeded sample data
    (see wi_ingestion/main.py's seed_sample_data): those episodes are
    written straight into the graph and deliberately have no CalendarEvent
    Postgres row or topic_links entry at all, so both of
    compute_events_result's own sources - Postgres-backed
    topic_link_raw_item_ids and the category/keyword-filtered half of
    matching_episodes - can never find them regardless of wording. Found
    2026-09: "What are my upcoming meetings?" and "Do I have any meetings
    coming up?" gave DIFFERENT, inconsistent answers (one wrongly included
    a flight and a dentist appointment as "meetings") because neither
    structured domain ever fired for either question - both silently fell
    through to free-text retrieval, which has no reliable notion of what
    counts as a meeting versus any other calendar-ish content.
    """
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(user_id)
    source_prefix = SOURCE_PREFIX["calendar"]
    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (ep:Episodic {group_id: $group_id}) "
        "WHERE ep.source_description STARTS WITH $source_prefix "
        "RETURN DISTINCT ep.uuid AS uuid, ep.content AS content, ep.name AS name",
        group_id=group_id, source_prefix=source_prefix,
    )
    by_identity: Dict[str, str] = {}
    for e in records:
        by_identity.setdefault(_event_identity_from_episode(dict(e)), _bare_title(e["name"]))

    titles = sorted(t for t in by_identity.values() if t)
    return {"count": len(by_identity), "titles": titles}


async def compute_event_history_result(user_id: uuid.UUID, title: str) -> Dict:
    """"Has my meeting X been rescheduled?" / "when was X originally
    scheduled?" - genuinely NOT a free-text-answerable question: it needs
    comparing multiple episode versions of the same real event against
    each other, which is a computation, not a fact any single retrieved
    passage states. Same principle as every other domain in this module -
    an LLM asked to notice "these 3 retrieved snippets about the same
    meeting have different times, so it must have moved" reliably misses
    it, so this computes it directly instead.

    CalendarEvent.title/start_time is upserted in place on every re-sync
    (see wi_ingestion/persistence.persist_calendar_event) - it always
    holds the CURRENT, latest-known time, not history. Graphiti's episodes
    are the opposite: additive, never replaced, so every past version's
    start_time survives in the graph even after Postgres moves on - that
    history is read from there, via the same (title, start_time) identity
    _event_identity_from_episode already relies on for exact counting.
    """
    async with db_manager.session() as session:
        row = (await session.execute(
            select(CalendarEvent.title, CalendarEvent.start_time)
            .where(CalendarEvent.user_id == user_id, CalendarEvent.title.ilike(title))
            .order_by(CalendarEvent.start_time.desc())
        )).first()
    if not row:
        return {"title": title, "found": False}
    current_title, current_start = row
    current_iso = current_start.isoformat()

    episodes = await matching_episodes(user_id, [current_title], None, source="calendar")
    seen_start_times = set()
    for e in episodes:
        match = _START_TIME_RE.search(e.get("content") or "")
        if match:
            seen_start_times.add(_normalize_start_time(match.group(1)))

    superseded = sorted(t for t in seen_start_times if t != current_iso)
    return {
        "title": current_title,
        "found": True,
        "current_start_time": current_iso,
        "was_rescheduled": bool(superseded),
        "reschedule_count": len(superseded),
        "superseded_start_times": superseded,
    }


async def compute_event_attendees_result(user_id: uuid.UUID, title: str) -> Dict:
    """"Who's attending my meeting X?" - deterministic, from
    CalendarEvent.attendees (the real Google Calendar attendee list,
    stored as JSONB at ingestion), never from Graphiti's free-text
    Person-MENTIONS extraction.

    Found necessary 2026-09, golden-suite evidence: a meeting's real
    Attendees line named exactly one person, but its episode content also
    included an unrelated narrative sentence ("Group discussion summary:
    Deepa Moore, Stella Thompson, Carlos Wang compared options...") - the
    other two names are just mentioned in passing, not real attendees, yet
    Graphiti's own extraction creates a Person-MENTIONS edge for every
    name it finds anywhere in the text, so free-text retrieval answered
    with all three as if they were all attendees. The real attendee list
    was always sitting right there in Postgres, never needing extraction
    or inference at all.
    """
    async with db_manager.session() as session:
        row = (await session.execute(
            select(CalendarEvent.title, CalendarEvent.attendees)
            .where(CalendarEvent.user_id == user_id, CalendarEvent.title.ilike(title))
            .order_by(CalendarEvent.start_time.desc())
        )).first()
    if not row:
        return {"title": title, "found": False, "attendees": []}
    current_title, attendees = row
    names = [a.get("name") or a.get("email") for a in (attendees or []) if a.get("name") or a.get("email")]
    return {"title": current_title, "found": True, "attendees": names}
