"""Exa research for critical questions, and the clarifying questions asked
before it. research_turn.py decides when, from the wi-criticality verdict.

Clarify: one fast-model call writes the questions this question needs (no
set number, at least one), skipping what the user already said. The reply
is marked in the thread (clarify_message) so the next turn knows what was
asked.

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
from wi_rag.answer.helpers import answer_from_general_knowledge

from ..config import get_settings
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

_WRITE_PROMPT = """You are Wi, replying on WhatsApp. Answer the user's question using the numbered sources below: pages found on the web, ideally written by people who did this themselves.

Today is {today}. Use it for anything date-sensitive; never present a past year's dates or events as upcoming.
The user's details: {details}

- Tailor the answer to those details. If the sources assume a different country or budget, say so briefly.
- Prefer what people actually did and how it went over generic advice, and say when a point comes from experience ("people who went in December say ...").
- Give a clear answer: for "suggest"/"which" questions 2-4 different options (not one option split into parts), each in 2-3 short lines with why it fits and practical details (rough cost, what to book early) when the sources give them; for "how do I" questions 3-6 concrete steps.
- Cite with [1], [2] right after the claim each source supports. Only state facts the sources support; if something important isn't covered, say so in one line instead of guessing.
- WhatsApp formatting only: *bold* with single asterisks, "- " for bullets. No # headings, no **double asterisks**, no tables, no markdown links.
- At most 1,000 characters: this is a WhatsApp message.
- End with one short line offering a useful next step (a day-by-day plan, a budget split, more options).
Do not write a source list; it is added after your answer."""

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
    system = _WRITE_PROMPT.format(today=_today(tz_name), details=details or "none given")
    prompt = f"Question: {question}\n\nSources:\n\n{_sources_block(results)}"
    answer = await asyncio.to_thread(client.complete, system, prompt, 900, None, 0.3)
    return with_source_links(answer.strip(), results)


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


_CLARIFY_PROMPT = """The user asked Wi (a WhatsApp assistant) an important question. Before researching it, ask the clarifying questions whose answers would change the advice: e.g. for a trip, where they're starting from, budget per person, how many people, how many days, the vibe; for a career or money decision, their current situation, timeline and constraints.

- Ask exactly as many as this question needs - there is no set number. One is fine when only one thing matters or the user already gave most details; a big, open decision may need more. Always ask at least one.
- Number them if there is more than one.
- Never ask for something the question or the user's details already say, and never ask something whose answer wouldn't change the advice.
- Each question under 12 words.
- Start with one short line that shows you understood the question (no "Great question").
- End with: Reply with your answers, or "just suggest" and I'll go ahead.
- WhatsApp formatting only: *bold* with single asterisks, no # headings, no **double asterisks**.
Return only the message."""

_CLARIFY_FALLBACK = (
    "Happy to look into this properly. A few quick questions first:\n"
    "1. Where are you (city or country)?\n"
    "2. What budget or timeline are you working with?\n"
    "3. Anything you'd like more of, or want to avoid?\n\n"
    'Reply with your answers, or "just suggest" and I\'ll go ahead.'
)


async def clarifying_questions(question: str, details: str, user_id: uuid.UUID) -> str:
    """The questions Wi asks before researching an important question:
    written for this question, skipping what the user already said."""
    tz_name = await _timezone(user_id)
    prompt = f"Question: {question}\nUser's details: {details or 'none given'}\nUser's time zone: {tz_name or 'unknown'}"
    try:
        client = fast_client(LLMUsage(Feature.AGENT_RESEARCH, user_id))
        text = await asyncio.to_thread(client.complete, _CLARIFY_PROMPT, prompt, 300, None, 0.3)
    except Exception:
        logger.warning("clarifying questions failed, using the standard ones", exc_info=True)
        return _CLARIFY_FALLBACK
    return text.strip() or _CLARIFY_FALLBACK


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


def recent_user_messages(messages: Sequence[BaseMessage], count: int = 4) -> str:
    """The user's last few messages, oldest first: the details they've given."""
    texts = [m.content for m in messages if isinstance(m, HumanMessage) and isinstance(m.content, str)]
    return " | ".join(texts[-count:])


_ADVICE_PROMPT = """Classify the user's WhatsApp message to their assistant. Answer with exactly one word.

ADVICE - they want advice, a recommendation, a decision or a plan where other people's real experiences help: where to go, what to choose or buy, whether to do something, how to approach something big (a trip, a career move, money, health, relationships, an event).
OTHER - anything else: an action on their own email, calendar, reminders or food orders; a question about their own data; a simple fact or news; small talk."""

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


async def wants_advice(message: str, user_id: uuid.UUID) -> bool:
    """For a message the criticality service called critical. On failure:
    False, so the agent handles it as before."""
    return await _one_word(_ADVICE_PROMPT, f"Message: {message}", ("ADVICE", "OTHER"), "OTHER", user_id) == "ADVICE"


async def answers_clarification(question: str, message: str, user_id: uuid.UUID) -> bool:
    """On failure: True - the user was just asked, so their reply most
    likely answers it."""
    prompt = f"The user's question: {question}\nTheir next message: {message}"
    return await _one_word(_FOLLOWUP_PROMPT, prompt, ("ANSWER", "OTHER"), "ANSWER", user_id) == "ANSWER"
