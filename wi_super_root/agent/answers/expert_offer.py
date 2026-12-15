"""The expert who follows a researched answer on WhatsApp - the same rule
and the same expert as the website's card (wi_expert/expert_chats/suggest.py):

only when get_answer decided "research" this turn (clarification done; the
criticality score at the threshold, a plan or a possible emergency), wi-expert
picks the listed expert who fits the complete question, or none, and opens
(or reuses) the user's one chat with that expert with the question in it. The
WhatsApp message names them, says why they fit and the price, and links into
that chat (a short link that signs the user in, /c/{token}). When nobody
listed fits: NO_EXPERT_YET ("stay tuned").

Any failure is no message: the user already has their answer. Never logs
the question or the answer.
"""
import logging
import uuid

import httpx
from pydantic import ValidationError

from wi_common.security.gate import EXPERT_SUGGEST_PATH, NO_EXPERT_YET, USER_ID_HEADER, ExpertCard
from wi_common.security.service_auth import service_headers
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.answers.expert_offer")

_TIMEOUT = httpx.Timeout(15.0, connect=5.0)


def message(card: ExpertCard, link: str) -> str:
    """The WhatsApp text: who, why for them, the price, the way in."""
    lines = [f"*Best match: {card.name}*"]
    if card.headline:
        lines.append(card.headline)
    if card.reason:
        lines.append(f"Why for you: {card.reason}")
    if card.price:
        lines.append(f"{card.price}" + (f" · {card.duration_minutes} min call" if card.duration_minutes else ""))
    lines.append("")
    lines.append(f"Chat with {card.first_name} free: {link}")
    return "\n".join(lines)


def kept_text(sent: str) -> str:
    """The offer as kept in the WhatsApp conversation: the chat link carries
    a sign-in token, so it is never stored - "(link sent)" stands in for it."""
    return "\n".join(
        " ".join("(link sent)" if word.startswith(("http://", "https://")) else word for word in line.split(" "))
        for line in sent.split("\n")
    )


async def offer(user_id: uuid.UUID, question: str, answer: str) -> str | None:
    """The message to send after the answer: the expert, NO_EXPERT_YET when
    none fits, or None (not configured, or a failure)."""
    base = get_settings().app.expert_server_url.strip().rstrip("/")
    if not base or not question.strip() or not answer.strip():
        return None
    try:
        async with httpx.AsyncClient(base_url=base, timeout=_TIMEOUT) as client:
            picked = await client.post(EXPERT_SUGGEST_PATH, json={"question": question[:4000], "answer": answer[:20000]},
                                       headers={**service_headers(), USER_ID_HEADER: str(user_id)})
            if picked.status_code != 200:
                return None
            if picked.json() is None:
                return NO_EXPERT_YET        # nobody listed fits: say so (owner, 2026-12-15)
            card = ExpertCard.model_validate(picked.json())
            if card.chat_id is None:
                return None
            linked = await client.post(f"/internal/expert-chats/{card.chat_id}/link", json={"for": "user"},
                                       headers=service_headers())
            if linked.status_code != 200:
                logger.warning("expert chat link refused", extra={"status": linked.status_code})
                return None
            link = str(linked.json().get("url") or "")
    except (httpx.HTTPError, ValueError, ValidationError) as error:
        logger.warning("expert offer unavailable", extra={"user_id": str(user_id), "error": type(error).__name__})
        return None
    if not link:
        return None
    logger.info("expert offered on whatsapp", extra={"user_id": str(user_id), "expert_id": str(card.expert_id)})
    return message(card, link)
