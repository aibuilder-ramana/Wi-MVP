"""Wi-Bots dispatch - runs first in PIPELINE, ahead of ClassifyIntent, so a
question a bot can answer never reaches the knowledge-graph retrieval path
at all. Behind two independent flags (FeatureFlags.email_tools_shadow_enabled
/ email_tools_enabled, both default False - see its docstring for why two,
not one) plus a per-account allowlist for the live path, so this step is a
true no-op for every account until explicitly turned on.

Shadow mode classifies and records ctx.shadow_tool_decision (see
QueryContext) but never sets ctx.answer - the rest of the pipeline runs
exactly as it would have otherwise. Live mode, additionally, actually
calls the wi-email MCP bot and sets ctx.answer, which short-circuits
everything after it (see run_pipeline's is_done check).
"""
import asyncio
import logging
import uuid

from sqlalchemy import select

from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import GoogleConnection, GoogleConnectionStatus, User
from wi_data_access.pipeline import Step
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.demo import has_connected_google
from wi_data_access.utils.internal_auth import issue_internal_token
from llm_gateway.clients import build_client

from ...bots.mcp_client import BotCallError, call_bot_tool
from ...config import get_settings
from ..context import QueryContext

logger = logging.getLogger("wi_super_root.bots")

_CLASSIFY_SYSTEM_PROMPT = (
    "A personal assistant decides whether answering this question requires "
    "searching or reading the user's Gmail inbox - e.g. summarizing recent "
    "mail, finding a specific message or thread, or checking what someone "
    "emailed about. Reply with exactly one word: EMAIL_SEARCH if it does, "
    "or NONE if it's unrelated to email (general knowledge, people/Circle "
    "recommendations, calendar, anything else)."
)

_QUERY_BUILD_SYSTEM_PROMPT = (
    "Convert this request into a Gmail search query using Gmail's own "
    "search operators (after:, before:, newer_than:, from:, subject:, "
    "is:unread, etc - combine with spaces for AND). Today's date is "
    "{today}. Reply with ONLY the query string, no explanation, no quotes."
)

_SYNTHESIZE_SYSTEM_PROMPT = (
    "Answer the user's question using only the Gmail data below: a list of "
    "matching messages (subject, sender, snippet), plus the full body text "
    "of the most relevant threads. Prefer the full thread content over a "
    "snippet wherever both are present for the same thread. Be concise, "
    "reference specific senders/subjects where relevant, and say plainly "
    "if the results don't actually answer the question - never invent "
    "content not present in them."
)


class WiBotsDispatch(Step[QueryContext]):
    # Caps how many of email_search's matches get a full email_get_thread
    # follow-up call - search can return up to 20 results, and fetching
    # every one's full body would be 20 extra Gmail round-trips for one
    # reply. 5 covers the common "summarize today" shape without the
    # latency of fetching everything.
    _MAX_THREADS_FOR_SYNTHESIS = 5

    async def run(self, ctx: QueryContext) -> None:
        flags = get_data_access_settings().feature_flags
        if not flags.email_tools_shadow_enabled and not flags.email_tools_enabled:
            return  # the overwhelmingly common case today: zero added cost

        decision = await self._classify(ctx.question)
        # Recorded either way, not just on a positive match - a null
        # shadow_tool_decision would otherwise be indistinguishable from
        # "shadow mode never ran for this query," making it impossible to
        # measure false positives/negatives (did the classifier correctly
        # say NONE on a non-email question?) from QueryEvent data alone.
        ctx.shadow_tool_decision = "NONE" if decision == "NONE" else f"wi-email.{decision.lower()}"
        if decision == "NONE":
            return

        if not flags.email_tools_enabled:
            return  # shadow-only: decision recorded, pipeline continues unchanged

        user = await self._load_user(ctx.user_id)
        if user is None or user.phone_number not in flags.email_tools_allowed_phones:
            return

        if not await has_connected_google(ctx.user_id):
            return

        connection = await self._active_google_connection(ctx.user_id)
        if connection is None:
            return

        try:
            ctx.answer = await self._run_email_search(ctx.user_id, connection.id, ctx.question)
        except BotCallError:
            # Falls through to the rest of the pipeline (graph retrieval)
            # rather than surfacing a bot-specific error to the user - a
            # Wi-Bots outage should degrade to today's existing behavior,
            # not break the whole reply.
            logger.warning("wi-email bot call failed, falling back to normal pipeline", exc_info=True)

    async def _classify(self, question: str) -> str:
        try:
            cfg = get_settings().llm
            client = build_client(cfg.provider, cfg.fast_model or cfg.model, cfg.api_key, cfg.base_url)
            result = await asyncio.to_thread(
                client.complete, _CLASSIFY_SYSTEM_PROMPT, question, 10, temperature=0.0
            )
            label = result.strip().upper()
            return label if label in ("EMAIL_SEARCH", "NONE") else "NONE"
        except Exception:
            logger.exception("Wi-Bots dispatch classification failed, defaulting to NONE")
            return "NONE"

    async def _load_user(self, user_id: uuid.UUID) -> "User | None":
        async with db_manager.session() as session:
            result = await session.execute(select(User).where(User.id == user_id))
            return result.scalars().first()

    async def _active_google_connection(self, user_id: uuid.UUID) -> "GoogleConnection | None":
        async with db_manager.session() as session:
            result = await session.execute(
                select(GoogleConnection).where(
                    GoogleConnection.user_id == user_id,
                    GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
                )
            )
            return result.scalars().first()

    async def _build_gmail_query(self, question: str) -> str:
        from datetime import date

        cfg = get_settings().llm
        client = build_client(cfg.provider, cfg.fast_model or cfg.model, cfg.api_key, cfg.base_url)
        system = _QUERY_BUILD_SYSTEM_PROMPT.format(today=date.today().isoformat())
        result = await asyncio.to_thread(client.complete, system, question, 40, temperature=0.0)
        return result.strip()

    async def _run_email_search(self, user_id: uuid.UUID, connection_id: uuid.UUID, question: str) -> str:
        bots_cfg = get_settings().bots
        gmail_query = await self._build_gmail_query(question)
        token = issue_internal_token(user_id, str(connection_id), "wi-email", ["gmail.read"])
        search_result = await call_bot_tool(
            bots_cfg.wi_email_url, token, "email_search",
            {"query": gmail_query, "max_results": 20}, bots_cfg.call_timeout_seconds,
        )
        threads = await self._fetch_top_threads(token, bots_cfg, search_result)
        return await self._synthesize(question, search_result, threads)

    async def _fetch_top_threads(self, token: str, bots_cfg, search_result: dict) -> list[dict]:
        """Full bodies for the first few distinct threads in search_result,
        so synthesis can ground an answer in actual message content, not
        just subject-line/snippet guesses - see _SYNTHESIZE_SYSTEM_PROMPT.
        One email_get_thread failure (a deleted message, a transient
        Gmail error) only drops that one thread's full body; synthesis
        still has its snippet from search_result either way.
        """
        results = search_result.get("results", []) if isinstance(search_result, dict) else []
        thread_ids: list[str] = []
        for r in results:
            thread_id = r.get("thread_id")
            if thread_id and thread_id not in thread_ids:
                thread_ids.append(thread_id)
            if len(thread_ids) >= self._MAX_THREADS_FOR_SYNTHESIS:
                break

        threads = []
        for thread_id in thread_ids:
            try:
                threads.append(await call_bot_tool(
                    bots_cfg.wi_email_url, token, "email_get_thread",
                    {"thread_id": thread_id}, bots_cfg.call_timeout_seconds,
                ))
            except BotCallError:
                logger.warning("email_get_thread failed for %s, continuing with snippet only", thread_id, exc_info=True)
        return threads

    async def _synthesize(self, question: str, search_result: dict, threads: list[dict]) -> str:
        cfg = get_settings().llm
        client = build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url)
        prompt = (
            f"Question: {question}\n\n"
            f"Gmail search results (summaries):\n{search_result}\n\n"
            f"Full thread content for the most relevant results:\n{threads}"
        )
        return await asyncio.to_thread(client.complete, _SYNTHESIZE_SYSTEM_PROMPT, prompt, 400, temperature=0.0)
