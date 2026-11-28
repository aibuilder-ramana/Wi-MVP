"""Exa research for critical requests, and the helpers for the clarifying
questions asked before it. clarify/router.py decides when: a critical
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
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from llm_gateway.clients import acomplete, build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.utils.whatsapp_style import WHATSAPP_STYLE
from wi_rag.answer.helpers import answer_from_general_knowledge
from wi_super_root.config import get_settings
from wi_super_root.drafts.confirm import fast_client
from wi_super_root.research import exa as _exa
from wi_super_root.user.timezone import stored_timezone
from wi_super_root.whatsapp.formatting import without_emoji

logger = logging.getLogger("wi_super_root.agent.research")


_PLAN_PROMPT = """You write web search queries for a research assistant. The search engine matches on MEANING: a query written like the page you want to find works best.

Return JSON: {{"queries": [...], "video_query": "...", "country": "XX"}}
- "queries": exactly {count} queries. The first is the question restated with the user's details. The others are written like a first-hand post by someone who already did it, e.g. for "which laptop for video editing under 1 lakh": "I edit 4K video on a laptop I bought for under 1 lakh: what worked and what I'd buy instead". Include the details that change the answer (where from, budget, group size, month, preferences).
- "video_query": a short query for a YouTube video that would genuinely help them do this (a walkthrough, an experience vlog, an expert explainer), e.g. "Japan 7 day itinerary with kids first time".
- If the user hasn't chosen yet (a destination, a product), don't pick one for them in the queries: search for the options people compared.
- Their area and city may go in a query when the question is local. Never put names, email addresses, phone numbers, employers or job titles in a query.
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

*Cost* - ONLY when the user gave a budget: one or two lines adding up the main costs, using ONLY figures stated in the sources, each with its [n], and saying plainly whether it fits the budget. If the sources don't give enough figures to add up, say exactly that in one line instead of estimating.

*Watch out* - 1-2 bullets: the mistakes people who did this say to avoid [n]. Leave this out if the sources don't say.

*Next step:* <one line: the single thing to do right now, and what Wi can do next (a day-by-day plan, a budget split, a reminder)>.

Rules:
- Every step must be something the user can actually do, not a description ("Book a 6-person villa in Anjuna by Dec 1, ~₹2,500 per head a night [2]", not "Goa has good villas").
- Prefer what people actually did and how it went over generic advice ("people who went in December say ...").
- Tailor every step to their details; if the sources assume a different country or budget, say so briefly.
- Check the advice fits THEIR constraints (team size, timeline, age, budget, plans). If the usual answer doesn't fit them, say so and adapt it (e.g. for 3 developers in 3 months: one well-structured app first, not microservices).
- Prefer sources written by people who did it (their own blog, a forum post, an engineering write-up) over sites selling the thing.
- Never recommend a specific doctor, clinic, school, agency or shop whose only source is its own website or an ad; never copy a phone number. Instead tell them how to choose (qualifications, independent reviews, what to ask), and name options only when an independent source mentions them.
- Health questions MUST: say which kind of specialist to see and what to prepare, list the warning signs that need urgent care the same day, and include this exact line after the steps: "_This is general information, not a diagnosis._" Legal or money decisions: say when to get a qualified professional.
- Cite with [1], [2] right after the step or fact each source supports. Only state facts the sources support; if something important isn't covered, say so in one line instead of guessing.
- Bold only the first few words of a step (the action), never a whole step.
- Do not write a source list or video links; they are added after your answer.
- Videos: if "Videos" are listed below, end your reply with one line "VIDEOS: V1, V3" naming the ones (at most 2) that would genuinely help them do this - a walkthrough, an experience, an expert explaining it - and never an advert, a channel promoting its own clinic, school or agency, or one off-topic. Write "VIDEOS: none" if none qualify.

{style}"""

_REVIEW_PROMPT = """You check a draft WhatsApp answer before it is sent. Today is {today}.
The user's question: {question}
The user's details: {details}

Check the draft against every rule below. Fix only what breaks a rule, keep everything else exactly as written (shape, headings, steps, [n] citations, the final "VIDEOS:" line), and return the full corrected answer - nothing else, no comments.

1. FIT: the one-line recommendation and the steps must fit the user's details. If the draft recommends something its own Cost line or sources show is over their budget, or that doesn't fit their constraints (team size, timeline, ages, plans), change the recommendation to the best option that fits, and mention the other as an alternative with its trade-off.
2. NO SELF-PROMOTION: if the draft names a specific doctor, clinic, school, agency or shop and the only source for it ([n]) is that business's own website (see the source list: its title or domain is the business), remove the name and instead tell the user how to choose (qualifications, independent reviews such as Practo or Google ratings, what to ask). Never keep a phone number.
3. COSTS: every figure must have a [n]. Remove any figure without one; if the Cost line has no cited figures left, replace it with "The sources don't give enough prices to add up - check current fares and rates."
4. HEALTH: a health answer must list urgent warning signs and include the line "_This is general information, not a diagnosis._"
5. VIDEOS: the "VIDEOS:" line must not name a video that is an advert or promotes a clinic, school or agency (see the video titles); drop those.

Sources:
{sources}

Videos:
{videos}"""

_CITATION_RE = re.compile(r"\[(\d{1,2})\]")
_UNKNOWN_CITATION_RE = re.compile(r"[ \t]*\[(\d{1,2})\]")   # with the space before it
_MAX_LISTED_SOURCES = 6


def _today(tz_name: str | None) -> str:
    now = datetime.now(UTC)
    if tz_name:
        with contextlib.suppress(ZoneInfoNotFoundError, ValueError):   # an unknown zone only loses the local date
            now = now.astimezone(ZoneInfo(tz_name))
    return f"{now:%A, %B} {now.day}, {now.year}"


@dataclass(frozen=True)
class Plan:
    queries: list[str]
    country: str | None = None
    video_query: str | None = None


def _parse_plan(raw: str, question: str, count: int) -> Plan:
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return Plan([question])
    queries = [q.strip() for q in data.get("queries") or [] if isinstance(q, str) and q.strip()][:count]
    country = data.get("country") if isinstance(data.get("country"), str) else ""
    country = country.strip().upper() if len(country.strip()) == 2 and country.strip().isalpha() else None
    video = data.get("video_query") if isinstance(data.get("video_query"), str) else ""
    return Plan(queries or [question], country, video.strip() or None)


async def _plan(question: str, details: str, tz_name: str | None, user_id: uuid.UUID) -> Plan:
    cfg = get_settings().agent
    system = _PLAN_PROMPT.format(count=cfg.research_queries, today=_today(tz_name))
    prompt = f"Question: {question}\nUser's details: {details or 'none given'}\nUser's time zone: {tz_name or 'unknown'}"
    try:
        client = fast_client(LLMUsage(Feature.AGENT_RESEARCH, user_id))
        raw = await acomplete(client, system, prompt, 400, {"type": "json_object"}, 0.2)
    except Exception:
        logger.warning("research plan failed, searching with the question as asked", exc_info=True)
        return Plan([question])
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


_VIDEOS = 2              # shown at most
_VIDEO_CANDIDATES = 4    # the writer picks from these


async def _videos(query: str | None, country: str | None, user_id: uuid.UUID) -> list[_exa.ExaResult]:
    """Up to four YouTube candidates; the writer picks at most two for
    "Watch" (choose_videos). Never fails the answer."""
    if not query:
        return []
    cfg = get_settings().agent
    try:
        found = await _exa.search(
            query, api_key=cfg.exa_api_key, num_results=4, usage=LLMUsage(Feature.AGENT_RESEARCH, user_id),
            country=country, include_domains=["youtube.com"],
        )
    except Exception:
        logger.warning("video search failed, answering without videos", exc_info=True)
        return []
    return [v for v in found if "/watch" in v.url or "youtu.be/" in v.url][:_VIDEO_CANDIDATES]


def _sources_block(results: list[_exa.ExaResult]) -> str:
    lines = []
    for i, r in enumerate(results, 1):
        date = f", {r.published}" if r.published else ""
        lines.append(f"[{i}] {r.title or r.url}{date}\n{r.passages}")
    return "\n\n".join(lines)


_VIDEO_CHOICE = re.compile(r"^\s*VIDEOS:\s*(.*)$", re.MULTILINE | re.IGNORECASE)


def choose_videos(answer: str, videos: Sequence[_exa.ExaResult]) -> tuple[str, list[_exa.ExaResult]]:
    """The writer's "VIDEOS: V1, V3" line: removed from the answer, and the
    videos it names kept (at most 2). No line, or "none": no videos."""
    match = _VIDEO_CHOICE.search(answer)
    if match is None:
        return answer, []
    picked: list[_exa.ExaResult] = []
    for n in re.findall(r"V(\d+)", match.group(1), re.IGNORECASE):
        index = int(n) - 1
        if 0 <= index < len(videos) and videos[index] not in picked:
            picked.append(videos[index])
    return _VIDEO_CHOICE.sub("", answer).rstrip(), picked[:_VIDEOS]


def _title(result: _exa.ExaResult, limit: int = 70) -> str:
    title = " ".join((result.title or "").split()) or result.url
    return title if len(title) <= limit else title[: limit - 1].rstrip() + "…"


def _video_label(video: _exa.ExaResult) -> str:
    title = _title(video)
    return "YouTube video" if title.startswith("http") else title


def with_source_links(answer: str, results: list[_exa.ExaResult], videos: Sequence[_exa.ExaResult] = ()) -> str:
    """The answer, then *Watch* (videos) and *Sources* (the pages it cited,
    in citation order, each with its title). Numbers the model made up (no
    such source) are removed from the text."""
    cited: list[int] = []
    for match in _CITATION_RE.finditer(answer):
        n = int(match.group(1))
        if 1 <= n <= len(results) and n not in cited:
            cited.append(n)
    answer = _UNKNOWN_CITATION_RE.sub(lambda m: m.group(0) if 1 <= int(m.group(1)) <= len(results) else "", answer).strip()
    listed = cited[:_MAX_LISTED_SOURCES] or list(range(1, min(3, len(results)) + 1))
    parts = [answer]
    if videos:
        parts.append("*Watch*\n" + "\n".join(f"▶ {_video_label(v)}\n{v.url}" for v in videos))
    if listed:
        parts.append("*Sources*\n" + "\n".join(f"[{n}] {_title(results[n - 1])}\n{results[n - 1].url}" for n in listed))
    return "\n\n".join(parts)


async def _write(  # noqa: PLR0913 - one research answer's inputs
    question: str, details: str, tz_name: str | None, results: list[_exa.ExaResult], user_id: uuid.UUID,
    videos: Sequence[_exa.ExaResult] = (),
) -> str:
    cfg = get_settings().agent
    client = build_client(cfg.provider, cfg.model, cfg.api_key, usage=LLMUsage(Feature.AGENT_RESEARCH, user_id))
    system = _WRITE_PROMPT.format(today=_today(tz_name), details=details or "none given", style=WHATSAPP_STYLE)
    prompt = f"Question: {question}\n\nSources:\n\n{_sources_block(results)}"
    if videos:
        prompt += "\n\nVideos:\n" + "\n".join(f"V{i}. {_title(v, 120)}" for i, v in enumerate(videos, 1))
    answer = await acomplete(client, system, prompt, 900, None, 0.2)
    answer = await _review(answer, question, details, tz_name, results, videos, user_id)
    answer, chosen = choose_videos(without_emoji(answer), videos)
    return with_source_links(answer.strip(), results, chosen)


async def _review(  # noqa: PLR0913 - the draft and what it must be checked against
    draft: str, question: str, details: str, tz_name: str | None, results: list[_exa.ExaResult],
    videos: Sequence[_exa.ExaResult], user_id: uuid.UUID,
) -> str:
    """A second, separate call checks the draft against the rules the writer
    was given - live, the writer alone still recommended a school its own
    Cost line said was over budget, and named a doctor from his own website.
    On any failure the draft goes out as written."""
    cfg = get_settings().agent
    sources = "\n".join(f"[{i}] {_title(r, 100)} - {r.url.split('/')[2] if r.url.count('/') >= 2 else r.url}"
                        for i, r in enumerate(results, 1))
    listed = "\n".join(f"V{i}. {_title(v, 120)}" for i, v in enumerate(videos, 1)) or "none"
    system = _REVIEW_PROMPT.format(today=_today(tz_name), question=question, details=details or "none given",
                                   sources=sources, videos=listed)
    try:
        client = build_client(cfg.provider, cfg.model, cfg.api_key, usage=LLMUsage(Feature.AGENT_RESEARCH, user_id))
        reviewed = await acomplete(client, system, f"Draft:\n\n{draft}", 1100, None, 0.0)
    except Exception:
        logger.warning("research review failed, sending the draft", exc_info=True)
        return draft
    reviewed = reviewed.strip()
    return reviewed if len(reviewed) >= 0.5 * len(draft) else draft    # a truncated review never replaces the answer


async def _fallback(question: str, details: str, tz_name: str | None, user_id: uuid.UUID) -> str:
    asked = f"{question}\n(My details: {details})" if details else question
    return str(await answer_from_general_knowledge(asked, user_id=user_id, today=_today(tz_name)))


async def research(question: str, details: str, user_id: uuid.UUID) -> str:
    cfg = get_settings().agent
    tz_name = await _timezone(user_id)
    if not cfg.exa_api_key:
        return await _fallback(question, details, tz_name, user_id)
    try:
        plan = await _plan(question, details, tz_name, user_id)
        results, videos = await asyncio.wait_for(
            asyncio.gather(_search(plan.queries, plan.country, user_id), _videos(plan.video_query, plan.country, user_id)),
            cfg.research_timeout_seconds,
        )
        if results:
            return await _write(question, details, tz_name, results, user_id, videos)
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


def clarify_message(text: str, question: str, message_id: str, needs_location: bool = False) -> AIMessage:
    mark = {"question": question, "needs_location": needs_location}
    return AIMessage(content=text, id=message_id, response_metadata={CLARIFY_MARK: mark})


def pending_mark(messages: Sequence[BaseMessage]) -> dict[str, object] | None:
    """What Wi asked about in its reply to the user's latest message, if
    that reply was clarifying questions: {"question", "needs_location"}."""
    last = _last_human_index(messages)
    if last is None:
        return None
    for message in messages[last + 1:]:
        mark = message.response_metadata.get(CLARIFY_MARK) if isinstance(message, AIMessage) else None
        if isinstance(mark, dict) and mark.get("question"):
            return mark
    return None


def _last_human_index(messages: Sequence[BaseMessage]) -> int | None:
    return next((i for i in range(len(messages) - 1, -1, -1) if isinstance(messages[i], HumanMessage)), None)


def pending_clarification(messages: Sequence[BaseMessage]) -> str | None:
    """The question Wi asked clarifying questions about, when that was Wi's
    reply to the user's latest message in `messages`; else None."""
    mark = pending_mark(messages)
    return str(mark["question"]) if mark else None


_FOLLOWUP_PROMPT = """The assistant asked the user clarifying questions about their question, and this is the user's next message. Answer with exactly one word.

ANSWER - it answers some of those questions, adds details, or tells the assistant to go ahead ("just suggest", "anything is fine", "skip").
OTHER - it is a different request or question."""


async def _one_word(system: str, prompt: str, labels: tuple[str, str], default: str, user_id: uuid.UUID) -> str:
    try:
        client = fast_client(LLMUsage(Feature.AGENT_RESEARCH, user_id))
        label = (await acomplete(client, system, prompt, 5, None, 0.0)).strip().upper()
    except Exception:
        logger.warning("research classifier failed", exc_info=True)
        return default
    return label if label in labels else default


async def answers_clarification(question: str, message: str, user_id: uuid.UUID) -> bool:
    """On failure: True - the user was just asked, so their reply most
    likely answers it."""
    prompt = f"The user's question: {question}\nTheir next message: {message}"
    return await _one_word(_FOLLOWUP_PROMPT, prompt, ("ANSWER", "OTHER"), "ANSWER", user_id) == "ANSWER"
