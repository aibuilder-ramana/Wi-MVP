"""The "improvised" demo flow (see config.DemoConfig and main.py's
_answer_and_reply/_safe_recommendation_addendum) - two independent pieces
for a demo account:

- get_mock_answer: the MAIN answer itself, replacing answer_query
  entirely - no graph read, and (per explicit direction) no fixed fact set
  either. The LLM fully improvises a plausible answer to anything, playing
  a fully working assistant with real access - never refuses.
- get_mock_recommendation_addendum: the separate "you might ask X" layer -
  a fixed-roster fallback used only when config.DemoConfig's
  expertise_template_user_id isn't set; when it IS set (the current
  production setup), main.py's _safe_recommendation_addendum bypasses this
  entirely and runs the real recommendation pipeline (expertise/steps)
  against that template account's real Expertise* data instead, which is
  what actually backs "who to ask" today.

Consistency across repeated or paraphrased questions comes entirely from
the cache below, not from a fixed fact list: every (question, answer) pair
is cached by the question's embedding (demo_answer_cache /
demo_recommendation_cache respectively), keyed by cosine similarity rather
than exact text - a paraphrase of an already-answered question reuses the
same (possibly invented) answer instead of generating a new,
different-sounding one.
"""
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from sqlalchemy import select

from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import (
    DemoAnswerCache,
    DemoRecommendationCache,
    ExpertisePerson,
    ExpertisePersonTopicScore,
    ExpertiseTopic,
    GoogleConnection,
    GoogleConnectionStatus,
)
from wi_data_access.utils.database import db_manager
from llm_gateway.clients import get_embeddings

from .llm import complete
from .prompts import DEMO_MOCK_ANSWER_SYSTEM_PROMPT, DEMO_MOCK_RECOMMENDATION_SYSTEM_PROMPT

logger = logging.getLogger("wi_super_root")

_NOT_FOUND = "NOT_FOUND"


async def is_demo_user(user_id: uuid.UUID) -> bool:
    """True iff this user's currently-active Google connection is the
    cloned demo identity (see google_connection.py's is_demo docstring) -
    the one signal main.py needs to decide which recommendation flow to
    use, without wi_super_root needing to know anything about
    wi_web_service's DEMO_GOOGLE_EMAIL config at all.
    """
    async with db_manager.session() as session:
        value = (await session.execute(
            select(GoogleConnection.is_demo)
            .where(
                GoogleConnection.user_id == user_id,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
            .limit(1)
        )).scalar_one_or_none()
    return bool(value)


async def _embed(text: str) -> List[float]:
    cfg = get_data_access_settings().llm
    embeddings, _ = await get_embeddings([text], cfg.embedding_api_key, cfg.embedding_model)
    return embeddings[0]


# "Zomato spends last week" asked today and the same question asked next
# week have nearly identical embeddings, so cosine-similarity caching alone
# would keep returning this week's invented dates forever (found via real
# production traffic, 2026-09: cached "last week" dates landed in a
# different month than the actual current date). Appended only to the text
# that gets EMBEDDED for cache lookup/storage, never to what the LLM
# itself sees - a relative-date question gets a coarse time bucket matching
# its own granularity (exact day for "today"/"yesterday", ISO week for
# "last week", month for "last month"), so the cache naturally expires
# itself as time moves past that bucket; a question with no date reference
# is untouched and keeps caching exactly as before.
_RELATIVE_DAY_RE = re.compile(r"\btoday\b|\byesterday\b|\blast \d+ days?\b|\bpast \d+ days?\b", re.IGNORECASE)
_RELATIVE_MONTH_RE = re.compile(r"\bmonths?\b", re.IGNORECASE)
_RELATIVE_DATE_RE = re.compile(
    r"\btoday\b|\byesterday\b|\bthis week\b|\blast week\b|\bpast week\b|"
    r"\bthis month\b|\blast month\b|\bpast month\b|\blast \d+ days?\b|"
    r"\bpast \d+ days?\b|\blast \d+ weeks?\b|\bpast \d+ weeks?\b|"
    r"\blast \d+ months?\b|\bpast \d+ months?\b|\brecent(ly)?\b",
    re.IGNORECASE,
)


def _dated_cache_key(question: str) -> str:
    if not _RELATIVE_DATE_RE.search(question):
        return question
    now = datetime.now(timezone.utc)
    if _RELATIVE_DAY_RE.search(question):
        bucket = now.strftime("%Y-%m-%d")
    elif _RELATIVE_MONTH_RE.search(question):
        bucket = now.strftime("%Y-%m")
    else:
        iso = now.isocalendar()
        bucket = f"{iso.year}-W{iso.week}"
    return f"{question} [as of {bucket}]"


async def _find_cached_answer(cache_model, embedding: List[float], threshold: float) -> Optional[str]:
    async with db_manager.session() as session:
        stmt = (
            select(
                cache_model.answer_text,
                cache_model.question_embedding.cosine_distance(embedding).label("distance"),
            )
            .order_by("distance")
            .limit(1)
        )
        row = (await session.execute(stmt)).first()
    if row is not None and (1 - row.distance) >= threshold:
        return row.answer_text
    return None


async def _cache_answer(cache_model, question: str, embedding: List[float], answer: str) -> None:
    async with db_manager.session() as session:
        session.add(cache_model(
            question_text=question, question_embedding=embedding, answer_text=answer,
        ))


async def _roster(roster_user_id: uuid.UUID) -> List[Tuple[str, str]]:
    """[(person_name, topic_label), ...] - the exact, closed set of
    people/topics the LLM is allowed to draw from (see module docstring).
    """
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(ExpertisePerson.name, ExpertiseTopic.label)
            .join(ExpertisePersonTopicScore, ExpertisePersonTopicScore.person_id == ExpertisePerson.id)
            .join(ExpertiseTopic, ExpertiseTopic.id == ExpertisePersonTopicScore.topic_id)
            .where(ExpertisePerson.user_id == roster_user_id)
            .order_by(ExpertisePersonTopicScore.expertise_score.desc())
        )).all()
    return [(name, label) for name, label in rows]


async def get_mock_recommendation_addendum(question: str, roster_user_id: uuid.UUID, threshold: float) -> str:
    """Best-effort - returns "" on any failure or genuine no-match, never
    raises (same contract as get_recommendation_addendum, see
    main.py's _safe_recommendation_addendum which wraps both identically).
    """
    try:
        roster = await _roster(roster_user_id)
        if not roster:
            return ""

        embedding = await _embed(question)

        cached = await _find_cached_answer(DemoRecommendationCache, embedding, threshold)
        if cached is not None:
            return "" if cached == _NOT_FOUND else cached

        roster_lines = "\n".join(f"{name} | {topic}" for name, topic in roster)
        prompt = f"Roster:\n{roster_lines}\n\nQuestion: {question}"
        answer = (await complete(DEMO_MOCK_RECOMMENDATION_SYSTEM_PROMPT, prompt, 100)).strip()

        await _cache_answer(DemoRecommendationCache, question, embedding, answer)
        return "" if answer == _NOT_FOUND else answer
    except Exception:
        logger.exception("get_mock_recommendation_addendum failed")
        return ""


async def get_mock_answer(question: str, threshold: float) -> Optional[str]:
    """The "improvised" flow's replacement for answer_query itself (see
    main.py) - never a real graph read, and (per explicit direction) no
    fixed fact set either: the LLM fully improvises a plausible answer to
    ANY question, playing a fully working assistant with real access.
    Consistency across repeated/paraphrased asks about the "same" invented
    fact comes entirely from the embedding cache below, not from a fixed
    list - the LLM is never asked the same question twice.

    Returns None (not "") on a genuine failure, distinct from the
    recommendation addendum's "" convention, since an addendum is optional
    extra content but a main answer with nothing to say still needs SOME
    reply sent back - the caller falls back to an honest "I don't have
    that" message, never silence. In practice the prompt makes this rare.
    """
    try:
        cache_key = _dated_cache_key(question)
        embedding = await _embed(cache_key)

        cached = await _find_cached_answer(DemoAnswerCache, embedding, threshold)
        if cached is not None:
            return None if cached == _NOT_FOUND else cached

        # The LLM otherwise has no idea what "today" is, so "last week"
        # invented dates in a different month than the real current date
        # (found via real production traffic, 2026-09) - telling it the
        # real date lets a relative range resolve to a range that's
        # actually consistent with it.
        today = datetime.now(timezone.utc).strftime("%A, %B %d, %Y")
        prompt = f"Today's date is {today}.\n\nQuestion: {question}"
        # 500 gives headroom for a multi-item improvised answer (e.g. a
        # spending breakdown or an inbox summary) - a smaller budget here
        # previously cut a real answer off mid-sentence (see git history).
        answer = (await complete(DEMO_MOCK_ANSWER_SYSTEM_PROMPT, prompt, 500)).strip()

        await _cache_answer(DemoAnswerCache, cache_key, embedding, answer)
        return None if answer == _NOT_FOUND else answer
    except Exception:
        logger.exception("get_mock_answer failed")
        return None
