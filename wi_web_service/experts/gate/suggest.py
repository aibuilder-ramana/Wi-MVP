"""The web chat's expert card, asked of wi-expert (wi_common.security.gate):
after Wi answers a member, which listed expert fits (or none); for the
history, the cards already shown. Like summary.py, it must never take the
chat down with it: wi-expert down, slow or answering anything unexpected is
logged and simply means no card."""
import logging
import uuid
from typing import Any

import httpx
from pydantic import ValidationError

from llm_gateway.telemetry import current_trace_id
from wi_common.security.gate import (
    EXPERT_MATCH_PATH,
    EXPERT_SUGGEST_PATH,
    EXPERT_SUGGESTIONS_PATH,
    REQUEST_ID_HEADER,
    USER_ID_HEADER,
    ExpertCard,
    ExpertCards,
    ExpertMatch,
    answer_digest,
)
from wi_common.security.service_auth import service_headers
from wi_web_service.experts.gate.proxy import CONNECT_SECONDS, get_client

logger = logging.getLogger("wi_web_service.experts.gate.suggest")

# One small model call on wi-expert; the answer is already written, so the card waits at most this long.
_SUGGEST_TIMEOUT = httpx.Timeout(connect=CONNECT_SECONDS, read=12.0, write=10.0, pool=CONNECT_SECONDS)
_READ_TIMEOUT = httpx.Timeout(connect=CONNECT_SECONDS, read=8.0, write=8.0, pool=CONNECT_SECONDS)


def _headers(user_id: uuid.UUID) -> dict[str, str]:
    return {**service_headers(), USER_ID_HEADER: str(user_id), REQUEST_ID_HEADER: current_trace_id() or uuid.uuid4().hex}


class NoFit:
    """wi-expert answered: no listed expert fits this question (not a failure)."""


NO_FIT = NoFit()


async def suggest(user_id: uuid.UUID, question: str, answer: str) -> ExpertCard | NoFit | None:
    """The card, NO_FIT when wi-expert found nobody, or None when it couldn't be asked."""
    try:
        response = await get_client().post(EXPERT_SUGGEST_PATH, headers=_headers(user_id), timeout=_SUGGEST_TIMEOUT,
                                           json={"question": question[:4000], "answer": answer[:20000]})
        if response.status_code != 200:
            logger.warning("expert card refused", extra={"status": response.status_code})
            return None
        body = response.json()
        return NO_FIT if body is None else ExpertCard.model_validate(body)
    except (httpx.HTTPError, ValueError, ValidationError) as error:
        logger.warning("expert card unavailable", extra={"error": type(error).__name__})
        return None


async def cards_by_digest(user_id: uuid.UUID, digests: list[str]) -> dict[str, ExpertCard]:
    """The stored cards for these answers only (the ones on screen, owner 2026-12-20)."""
    if not digests:
        return {}
    try:
        response = await get_client().get(EXPERT_SUGGESTIONS_PATH, headers=_headers(user_id), timeout=_READ_TIMEOUT,
                                          params=[("digest", d) for d in dict.fromkeys(digests)])
        if response.status_code != 200:
            return {}
        return {c.answer_digest: c for c in ExpertCards.model_validate(response.json()).cards}
    except (httpx.HTTPError, ValueError, ValidationError) as error:
        logger.warning("expert cards unavailable", extra={"error": type(error).__name__})
        return {}


async def match(user_id: uuid.UUID | None, question: str, about: str) -> ExpertMatch | NoFit | None:
    """The connector's expert (wi-expert EXPERT_MATCH_PATH), for a signed-in user or, with no
    user id, someone not signed in yet: the expert, NO_FIT, or None when wi-expert couldn't be asked."""
    headers = _headers(user_id) if user_id else {
        **service_headers(), REQUEST_ID_HEADER: current_trace_id() or uuid.uuid4().hex}
    try:
        response = await get_client().post(EXPERT_MATCH_PATH, headers=headers, timeout=_SUGGEST_TIMEOUT,
                                           json={"question": question[:4000], "about": about[:8000]})
        if response.status_code != 200:
            logger.warning("expert match refused", extra={"status": response.status_code})
            return None
        body = response.json()
        return NO_FIT if body is None else ExpertMatch.model_validate(body)
    except (httpx.HTTPError, ValueError, ValidationError) as error:
        logger.warning("expert match unavailable", extra={"error": type(error).__name__})
        return None


OPEN_CHAT_PATH = "/internal/expert-chats/open"


class ChatNotOpened(Exception):
    """wi-expert refused or couldn't be reached; `code` is its reason (e.g. own_expert)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


async def open_chat(user_id: uuid.UUID, expert_id: uuid.UUID, intro: str) -> str:
    """"Introduce me" (owner, 2026-12-29): the user's chat with this expert, opened (or reused)
    with `intro` as their message - the expert sees it at once. Returns the short link that
    signs the user into that chat (handed only to them, never logged)."""
    try:
        response = await get_client().post(OPEN_CHAT_PATH, headers=_headers(user_id), timeout=_SUGGEST_TIMEOUT,
                                           json={"user_id": str(user_id), "expert_id": str(expert_id),
                                                 "question": intro[:4000]})
    except httpx.HTTPError as error:
        raise ChatNotOpened("unavailable") from error
    if response.status_code != 200:
        try:
            code = str((response.json().get("detail") or {}).get("code") or response.status_code)
        except (ValueError, AttributeError):
            code = str(response.status_code)
        logger.warning("expert chat not opened", extra={"status": response.status_code, "code": code})
        raise ChatNotOpened(code)
    url = str(response.json().get("url") or "")
    if not url:
        raise ChatNotOpened("no_link")
    return url


def card_json(card: ExpertCard) -> dict[str, Any]:
    return card.model_dump(mode="json")


__all__ = ["ChatNotOpened", "answer_digest", "card_json", "cards_by_digest", "match", "open_chat", "suggest"]
