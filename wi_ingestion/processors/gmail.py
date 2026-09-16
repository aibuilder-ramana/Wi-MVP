"""Gmail message normalization: produces the raw text Graphiti extracts from.

No entity/relation extraction happens here. Graphiti's own LLM does that
directly from the `content` this returns (see GraphService.add_episode) -
pre-extracting entities ourselves would just redo Graphiti's job, and worse,
with a hand-rolled taxonomy instead of the LLM's judgment.

_clean_content is different from extraction - it removes boilerplate
(footers, unsubscribe blocks, tool branding) that dilutes the email's real
signal, without touching or summarizing any concrete fact in it. Nothing
downstream (Graphiti's extraction, keyword-search relevance scoring,
synthesis) gets less capable text as a result - it gets less noise.
"""
import asyncio
from typing import Any, Dict, Optional
from datetime import datetime

from bs4 import BeautifulSoup
from llm_gateway.clients import get_default_client

from ..config import get_settings
from ..config.connector_config import GmailConnectorConfig

_CLEAN_SYSTEM_PROMPT = (
    "You clean raw email text before it is stored for later search and use "
    "by another AI system. Remove text that carries no information: "
    "greetings, sign-offs, legal disclaimers, unsubscribe or "
    "preference-center text, app/brand marketing filler, repeated footers, "
    "and generic customer-support contact blocks (helplines, SMS "
    "shortcodes) unless the email is specifically about contacting "
    "support.\n\n"
    "Preserve every concrete fact exactly as written and in the same "
    "order: amounts, dates, times, names, reference or order numbers, "
    "account identifiers, links, and any other specific detail someone "
    "might ask about later. Do not summarize, paraphrase, reword, or "
    "shorten factual content - only remove text that adds no information. "
    "If nothing is safe to remove, return the text unchanged.\n\n"
    "Respond with only the cleaned text - no commentary, no preamble."
)


def _html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return soup.get_text(separator=" ", strip=True)


async def _clean_content(text: str) -> str:
    settings = get_settings().sync
    if len(text) < settings.gmail_content_clean_min_chars:
        return text
    try:
        client = get_default_client()
        cleaned = await asyncio.to_thread(
            client.complete, _CLEAN_SYSTEM_PROMPT, text, settings.gmail_content_clean_max_tokens
        )
        cleaned = cleaned.strip()
        return cleaned or text
    except Exception:
        return text


class GmailProcessor:
    """Normalizes a raw Gmail message into content ready for the graph."""

    def __init__(self, config: Optional[GmailConnectorConfig] = None):
        self.config = config or GmailConnectorConfig()

    async def process(self, raw_data: Dict[str, Any]) -> Dict[str, Any]:
        subject = raw_data.get('subject', '')
        # Most transactional/marketing email (order confirmations, bank
        # alerts, etc.) is HTML-only with no text/plain MIME part at all -
        # body_text comes back empty for those, and falling back straight
        # to Gmail's `snippet` (a ~100-200 char auto-generated preview,
        # deliberately truncated mid-sentence) was silently discarding the
        # entire real body, amounts and all. body_html is only used as a
        # last resort when there's truly no text/plain part.
        body_text = raw_data.get('body_text')
        if not body_text:
            body_html = raw_data.get('body_html')
            body_text = _html_to_text(body_html) if body_html else raw_data.get('snippet', '')
        sender = raw_data.get('from', '')
        recipients = raw_data.get('to', '')
        cc = raw_data.get('cc', '')

        # Participants go in the text itself, not just metadata - Graphiti's
        # extraction can only find "X emailed Y about Z" if X and Y are
        # visible in what it reads.
        header_lines = [f"Subject: {subject}", f"From: {sender}"]
        if recipients:
            header_lines.append(f"To: {recipients}")
        if cc:
            header_lines.append(f"Cc: {cc}")
        # Clean only the body - headers are already clean structured text,
        # no boilerplate to remove, and there's no reason to risk an LLM
        # call reformatting them. No length cap after this - cleaning is
        # what shrinks the content, not a character cutoff (that risks
        # slicing off a fact partway through, same reasoning as the
        # keyword-search relevance filter using scores instead of caps).
        cleaned_body = await _clean_content(body_text)
        content = "\n".join([*header_lines, "", cleaned_body])

        return {
            'source_id': raw_data.get('id'),
            'content': content,
            'title': f"Email: {subject}" if subject else "Email",
            'timestamp': datetime.utcnow().isoformat(),
            'metadata': {
                'connector_type': 'gmail',
                'message_id': raw_data.get('id'),
                'thread_id': raw_data.get('thread_id'),
                'sender': sender,
                'recipients': recipients,
                'labels': raw_data.get('labels', []),
                'internal_date': raw_data.get('internal_date'),
            },
        }
