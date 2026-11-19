"""Fast, synchronous suggestion matching for the search-as-you-type
dropdown - alias/keyword substring matching only, no LLM, so it can run on
every keystroke. The natural-language "ask" endpoint (POST
/api/circle/ask, see api/circle.py) is what invokes the LLM topic
resolution in ranking.py, only once the user commits to a full question
rather than picking a suggestion.
"""
import re
import uuid
from datetime import UTC, datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import ExpertisePerson, ExpertiseTopic

from .constants import CIRCLE_META, RELATIONSHIP_TYPE_LABEL, circle_for_person

_GROUP_WORDS = {
    "family": "family", "relatives": "family",
    "friend": "friends", "friends": "friends",
    "work": "work", "colleague": "work", "coworker": "work",
    "neighbo": "hood", "hood": "hood",
    "community": "community",
    "unsorted": "unsorted", "not sorted": "unsorted", "unknown": "unsorted",
}

_DORMANT_RE = re.compile(r"dormant|inactive|haven.?t talked|lost touch|6 months|six months")
_ACTIVE_RE = re.compile(r"^active|recent|talked this month")
_STRIP_RE = re.compile(
    r"^(who (knows|can help|could help)( me)?( about| with)?|experts? (on|in)|ask about|people who know)\s*",
)


def _days_since(iso_ts: str | None) -> int:
    if not iso_ts:
        return 9999
    try:
        then = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    except ValueError:
        return 9999
    return (datetime.now(UTC) - then).days


async def search_suggestions(session: AsyncSession, user_id: uuid.UUID, query: str) -> list[dict[str, Any]]:
    q = query.strip().lower()
    people_result = await session.execute(select(ExpertisePerson).where(ExpertisePerson.user_id == user_id))
    people = list(people_result.scalars().all())

    def circle_count(key: str) -> int:
        return sum(1 for p in people if circle_for_person(p.relationship or {}, p.circle_override) == key)

    if not q:
        dormant_count = sum(1 for p in people if _days_since((p.relationship or {}).get("last_interaction_at")) > 180)
        items = [
            {"type": "filter", "value": "dormant", "label": "People I haven't talked to in 6 months",
             "sub": f"{dormant_count} people"},
            {"type": "group", "value": "community", "label": CIRCLE_META["community"]["label"],
             "sub": f"{circle_count('community')} people"},
        ]
        unsorted_count = circle_count("unsorted")
        if unsorted_count:
            items.append({"type": "group", "value": "unsorted", "label": CIRCLE_META["unsorted"]["label"],
                          "sub": f"{unsorted_count} people"})
        return [{"title": "TRY", "items": items}]

    groups: list[dict[str, Any]] = []
    stripped = _STRIP_RE.sub("", q).rstrip("?").strip()

    topics_result = await session.execute(select(ExpertiseTopic).where(ExpertiseTopic.user_id == user_id))
    topics = list(topics_result.scalars().all())
    topic_hits = [
        t for t in topics
        if stripped and (
            stripped in t.label.lower()
            or any(stripped in alias.lower() or alias.lower() in stripped for alias in (t.aliases or []))
        )
    ]
    if topic_hits:
        groups.append({
            "title": "WHO KNOWS ABOUT",
            "items": [
                {"type": "topic", "value": t.id, "label": t.label, "sub": "ranked by expertise and closeness"}
                for t in topic_hits[:3]
            ],
        })

    group_hits: list[str] = []
    for word, key in _GROUP_WORDS.items():
        if (word in q or (len(q) >= 3 and word.startswith(q))) and key not in group_hits:
            group_hits.append(key)
    if group_hits:
        groups.append({
            "title": "GROUPS",
            "items": [
                {"type": "group", "value": key, "label": CIRCLE_META[key]["label"],
                 "sub": f"{circle_count(key)} people"}
                for key in group_hits
            ],
        })

    filter_hits = []
    if _DORMANT_RE.search(q):
        filter_hits.append(("dormant", "No contact in 6+ months"))
    if _ACTIVE_RE.search(q):
        filter_hits.append(("active", "Talked in the last 30 days"))
    if filter_hits:
        def filter_count(key: str) -> int:
            if key == "dormant":
                return sum(1 for p in people if _days_since((p.relationship or {}).get("last_interaction_at")) > 180)
            return sum(1 for p in people if _days_since((p.relationship or {}).get("last_interaction_at")) <= 30)

        groups.append({
            "title": "FILTERS",
            "items": [{"type": "filter", "value": k, "label": label, "sub": f"{filter_count(k)} people"}
                      for k, label in filter_hits],
        })

    person_hits = [
        p for p in people
        if q in p.name.lower() or q in RELATIONSHIP_TYPE_LABEL.get((p.relationship or {}).get("type") or "", "").lower()
    ][:5]
    if person_hits:
        groups.append({
            "title": "PEOPLE",
            "items": [
                {"type": "person", "value": p.id, "label": p.name,
                 "sub": f"{RELATIONSHIP_TYPE_LABEL.get((p.relationship or {}).get('type') or '', 'Contact')} · "
                        f"{CIRCLE_META[circle_for_person(p.relationship or {}, p.circle_override)]['label']}"}
                for p in person_hits
            ],
        })

    return groups
