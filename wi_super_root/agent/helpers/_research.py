"""Exa research for critical requests, and the helpers for the clarifying
questions asked before it. research_turn.py decides when: a critical
request, once it is ready.

Clarifying questions come from readiness.py (only what's missing, none
when the message is clear). Wi's questions are marked in the thread
(clarify_message) so the next turn knows what was asked, and
answers_clarification tells whether the user's reply answers them.

Research:
    1. plan    - one fast-model call writes 2 Exa queries, one phrased like
                 a first-hand post, and the user's country code, from the
                 question, their details, time zone and today's date
    2. search  - the queries run on Exa at the same time; results are
                 merged, duplicates dropped, the best ~8 kept
    3. write   - the agent's model answers from those sources only, cites
                 them [1] [2], in WhatsApp formatting
    4. sources - the cited links are appended by code, so they are real

Without EXA_API_KEY, or when Exa fails or the budget is spent, the plain
web answer is used instead, with the date and the user's details added.

Privacy: only the search queries and a country code go to Exa. The plan
step is told to keep names, emails and employers out of them.
"""
import asyncio
import contextlib
import json
import logging
import re
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from llm_gateway.clients import build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.utils.whatsapp_style import WHATSAPP_STYLE
from wi_rag.answer.helpers import answer_from_general_knowledge

from ..config import get_settings
from ..whatsapp_format import without_emoji
from . import _exa
from ._confirmation_classifier import fast_client
from ._timezone import stored_timezone

logger = logging.getLogger("wi_super_root.agent.research")


_PLAN_PROMPT = """You write web search queries for a research assistant. The search engine matches on MEANING: a query written like the page you want to find works best.

Return JSON: {{"queries": [...], "country": "XX"}}
- "queries": exactly {count} queries. The first is the question restated with the user's details. The others are written like a first-hand post by someone who already did it, e.g. for "which laptop for video editing under 1 lakh": "I edit 4K video on a laptop I bought for under 1 lakh: what worked and what I'd buy instead". Include the details that change the answer (where from, budget, group size, month, preferences).
- If the user hasn't chosen yet (a destination, a product), don't pick one for them in the queries: search for the options people compared.
- Never put names, email addresses, phone numbers or employers in a query.
- "country": the user's ISO 3166-1 alpha-2 country code if the details or time zone make it clear (Asia/Kolkata -> IN), else "".

Today is {today}."""

_WRITE_PROMPT = """You are Wi, replying on WhatsApp. Using the numbered sources below (pages found on the web, ideally by people who did this themselves), tell the user what to DO: a short, point-wise plan of actionable steps.

Today is {today}. Use it for anything date-sensitive; never present a past year's dates or events as upcoming.
The user's details: {details}

Write it in this shape:

*<One line: the recommendation or decision, fitted to their details.>*
<If the details list things as "not given": one short line, e.g. "Assuming a mid-range budget and a 3-day trip.">

*Your options* - ONLY for "which / where / what should I pick" questions: 2-3 bullets, one line each: the option, why it fits them, rough cost [n].

*Steps*
1. <An action starting with a verb, with the specifics that make it doable: what exactly, when or by when, how much, where or with whom> [n]
2. ...
(3-6 steps, in the order they should be done. Each step one or two lines. A step the user can act on today comes first.)

*Watch out* - 1-2 bullets: the mistakes people who did this say to avoid [n]. Leave this out if the sources don't say.

*Next step:* <one line: the single thing to do right now, and what Wi can do next (a day-by-day plan, a budget split, a reminder)>.

Rules:
- Every step must be something the user can actually do, not a description ("Book a 6-person villa in Anjuna by Dec 1, ~₹2,500 per head a night [2]", not "Goa has good villas").
- Prefer what people actually did and how it went over generic advice ("people who went in December say ...").
- Tailor every step to their details; if the sources assume a different country or budget, say so briefly.
- Cite with [1], [2] right after the step or fact each source supports. Only state facts the sources support; if something important isn't covered, say so in one line instead of guessing.
- Do not write a source list; it is added after your answer.

{style}"""

_CITATION_RE = re.compile(r"\[(\d{1,2})\]")
_UNKNOWN_CITATION_RE = re.compile(r"[ \t]*\[(\d{1,2})\]")   # with the space before it
_MAX_LISTED_SOURCES = 5


def _today(tz_name: str | None) -> str:
    now = datetime.now(UTC)
    if tz_name:
        with contextlib.suppress(ZoneInfoNotFoundError, ValueError):   # an unknown zone only loses the local date
            now = now.astimezone(ZoneInfo(tz_name))
    return f"{now:%A, %B} {now.day}, {now.year}"


def _parse_plan(raw: str, question: str, count: int) -> tuple[list[str], str | None]:
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return [question], None
    queries = [q.strip() for q in data.get("queries") or [] if isinstance(q, str) and q.strip()][:count]
    country = data.get("country") if isinstance(data.get("country"), str) else ""
    country = country.strip().upper() if len(country.strip()) == 2 and country.strip().isalpha() else None
    return queries or [question], country


async def _plan(question: str, details: str, tz_name: str | None, user_id: uuid.UUID) -> tuple[list[str], str | None]:
    cfg = get_settings().agent
    system = _PLAN_PROMPT.format(count=cfg.research_queries, today=_today(tz_name))
    prompt = f"Question: {question}\nUser's details: {details or 'none given'}\nUser's time zone: {tz_name or 'unknown'}"
    try:
        client = fast_client(LLMUsage(Feature.AGENT_RESEARCH, user_id))
        raw = await asyncio.to_thread(client.complete, system, prompt, 400, {"type": "json_object"}, 0.2)
    except Exception:
        logger.warning("research plan failed, searching with the question as asked", exc_info=True)
        return [question], None
    return _parse_plan(raw, question, cfg.research_queries)


def merge_results(groups: list[list[_exa.ExaResult]], limit: int) -> list[_exa.ExaResult]:
    """Round-robin across the queries' result lists (each query's best
    first), dropping repeated URLs, so every query is represented."""
    merged: list[_exa.ExaResult] = []
    seen: set[str] = set()
    for rank in range(max((len(g) for g in groups), default=0)):
        for group in groups:
            if rank < len(group):
                result = group[rank]
                key = result.url.split("#")[0].rstrip("/").lower()
                if key not in seen:
                    seen.add(key)
                    merged.append(result)
    return merged[:limit]


async def _search(queries: list[str], country: str | None, user_id: uuid.UUID) -> list[_exa.ExaResult]:
    cfg = get_settings().agent
    usage = LLMUsage(Feature.AGENT_RESEARCH, user_id)
    calls = [
        _exa.search(q, api_key=cfg.exa_api_key, num_results=cfg.research_results_per_query, usage=usage, country=country)
        for q in queries
    ]
    outcomes = await asyncio.gather(*calls, return_exceptions=True)
    groups = [o for o in outcomes if isinstance(o, list)]
    if not groups:
        failure = next((o for o in outcomes if isinstance(o, BaseException)), None)
        raise _exa.ExaUnavailable("every Exa search failed") from failure
    return merge_results(groups, cfg.research_sources)


def _sources_block(results: list[_exa.ExaResult]) -> str:
    lines = []
    for i, r in enumerate(results, 1):
        date = f", {r.published}" if r.published else ""
        lines.append(f"[{i}] {r.title or r.url}{date}\n{r.passages}")
    return "\n\n".join(lines)


def with_source_links(answer: str, results: list[_exa.ExaResult]) -> str:
    """The answer plus the links it cited, in citation order. Numbers the
    model made up (no such source) are removed from the text."""
    cited: list[int] = []
    for match in _CITATION_RE.finditer(answer):
        n = int(match.group(1))
        if 1 <= n <= len(results) and n not in cited:
            cited.append(n)
    answer = _UNKNOWN_CITATION_RE.sub(lambda m: m.group(0) if 1 <= int(m.group(1)) <= len(results) else "", answer).strip()
    listed = cited[:_MAX_LISTED_SOURCES] or list(range(1, min(3, len(results)) + 1))
    links = "\n".join(f"[{n}] {results[n - 1].url}" for n in listed)
    return f"{answer}\n\n*Sources*\n{links}" if links else answer


async def _write(question: str, details: str, tz_name: str | None, results: list[_exa.ExaResult], user_id: uuid.UUID) -> str:
    cfg = get_settings().agent
    client = build_client(cfg.provider, cfg.model, cfg.api_key, usage=LLMUsage(Feature.AGENT_RESEARCH, user_id))
    system = _WRITE_PROMPT.format(today=_today(tz_name), details=details or "none given", style=WHATSAPP_STYLE)
    prompt = f"Question: {question}\n\nSources:\n\n{_sources_block(results)}"
    answer = await asyncio.to_thread(client.complete, system, prompt, 900, None, 0.3)
    return with_source_links(without_emoji(answer).strip(), results)


async def _fallback(question: str, details: str, tz_name: str | None, user_id: uuid.UUID) -> str:
    asked = f"{question}\n(My details: {details})" if details else question
    return str(await answer_from_general_knowledge(asked, user_id=user_id, today=_today(tz_name)))


async def research(question: str, details: str, user_id: uuid.UUID) -> str:
    cfg = get_settings().agent
    tz_name = await _timezone(user_id)
    if not cfg.exa_api_key:
        return await _fallback(question, details, tz_name, user_id)
    try:
        queries, country = await _plan(question, details, tz_name, user_id)
        results = await asyncio.wait_for(_search(queries, country, user_id), cfg.research_timeout_seconds)
        if results:
            return await _write(question, details, tz_name, results, user_id)
    except (_exa.ExaUnavailable, TimeoutError):
        logger.warning("research search unavailable, falling back to the plain web answer", exc_info=True)
    except Exception:
        # Includes the budget being spent: the fallback then refuses too and
        # the turn's own error handling answers the user.
        logger.exception("research failed, falling back to the plain web answer")
    return await _fallback(question, details, tz_name, user_id)


async def _timezone(user_id: uuid.UUID) -> str | None:
    try:
        return await stored_timezone(user_id)
    except Exception:
        logger.warning("could not read the user's time zone for research", exc_info=True)
        return None


# Marks Wi's clarifying-questions message in the thread (AIMessage
# response_metadata: kept by the checkpointer, never sent to the model
# provider), so the next turn knows what was asked.
CLARIFY_MARK = "wi_research_clarify"


def clarify_message(text: str, question: str, message_id: str) -> AIMessage:
    return AIMessage(content=text, id=message_id, response_metadata={CLARIFY_MARK: {"question": question}})


def _last_human_index(messages: Sequence[BaseMessage]) -> int | None:
    return next((i for i in range(len(messages) - 1, -1, -1) if isinstance(messages[i], HumanMessage)), None)


def pending_clarification(messages: Sequence[BaseMessage]) -> str | None:
    """The question Wi asked clarifying questions about, when that was Wi's
    reply to the user's latest message in `messages`; else None."""
    last = _last_human_index(messages)
    if last is None:
        return None
    for message in messages[last + 1:]:
        mark = message.response_metadata.get(CLARIFY_MARK) if isinstance(message, AIMessage) else None
        if isinstance(mark, dict) and mark.get("question"):
            return str(mark["question"])
    return None


_FOLLOWUP_PROMPT = """The assistant asked the user clarifying questions about their question, and this is the user's next message. Answer with exactly one word.

ANSWER - it answers some of those questions, adds details, or tells the assistant to go ahead ("just suggest", "anything is fine", "skip").
OTHER - it is a different request or question."""


async def _one_word(system: str, prompt: str, labels: tuple[str, str], default: str, user_id: uuid.UUID) -> str:
    try:
        client = fast_client(LLMUsage(Feature.AGENT_RESEARCH, user_id))
        label = (await asyncio.to_thread(client.complete, system, prompt, 5, None, 0.0)).strip().upper()
    except Exception:
        logger.warning("research classifier failed", exc_info=True)
        return default
    return label if label in labels else default


async def answers_clarification(question: str, message: str, user_id: uuid.UUID) -> bool:
    """On failure: True - the user was just asked, so their reply most
    likely answers it."""
    prompt = f"The user's question: {question}\nTheir next message: {message}"
    return await _one_word(_FOLLOWUP_PROMPT, prompt, ("ANSWER", "OTHER"), "ANSWER", user_id) == "ANSWER"
