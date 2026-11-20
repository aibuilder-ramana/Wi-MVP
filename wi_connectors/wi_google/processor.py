"""Gmail message normalization: turns a raw Gmail message into the clean
text + metadata every consumer reads (wi_rag builds the graph from it,
wi_nudges looks for deadlines in it).

No entity/relation extraction happens here - that is a consumer's job.

_clean_content is different from extraction - it removes boilerplate
(footers, unsubscribe blocks, tool branding) that dilutes the email's real
signal, without touching or summarizing any concrete fact in it. Nothing
downstream (graph extraction, search, deadline detection) gets less
capable text as a result - it gets less noise.
"""
import asyncio
import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from bs4 import BeautifulSoup

from llm_gateway.clients import build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_connectors.config import get_settings

logger = logging.getLogger("wi_connectors.wi_google.processor")

# Matches the point where a previous, quoted message starts - once any of
# these appears, everything from there on is prior conversation being
# quoted back, not something the actual sender is asserting now (a
# genuine correctness gap: quoted text previously rode straight through
# into what consumers extract from, so a stale/superseded statement in a
# quoted reply could be extracted as if freshly said by whoever hit
# "reply" - the exact "a copied quote must not become a new assertion by
# the forwarder" failure mode). The earliest match across all patterns
# wins. Deliberately conservative - only cuts at a well-known, standard
# quote marker; an unusual mail client's own format just leaves that one
# email uncut, same as before, rather than risk truncating real authored
# content that merely resembles a quote.
_QUOTE_START_PATTERNS = [
    re.compile(r"^-{2,}\s*Original Message\s*-{2,}", re.MULTILINE | re.IGNORECASE),
    re.compile(r"^_{5,}\s*$", re.MULTILINE),
    re.compile(r"^On .{0,120} wrote:\s*$", re.MULTILINE),
    re.compile(r"^From:\s*.+\n\s*Sent:\s*.+\n\s*To:\s*.+", re.MULTILINE),
    re.compile(r"^>", re.MULTILINE),
]


# Bumped whenever process()'s own deterministic behavior changes (quote
# stripping, header formatting) - separate from _CLEAN_PROMPT_VERSION,
# which only covers the LLM cleaning call specifically.
_PROCESSOR_VERSION = "gmail-processor-v2"


def _strip_quoted_content(text: str) -> str:
    cut_at = len(text)
    for pattern in _QUOTE_START_PATTERNS:
        match = pattern.search(text)
        if match:
            cut_at = min(cut_at, match.start())
    return text[:cut_at].rstrip()

# Bump whenever _CLEAN_SYSTEM_PROMPT's actual behavior changes (not for
# unrelated edits like typo fixes) - stamped onto every IngestionDocument's
# doc_metadata so a later question like "did this email get cleaned before
# or after the footer-stripping fix" is answerable from the data itself,
# matching the same extractor_model/extractor_version/prompt_version
# convention the Expertise subsystem already uses (see
# wi_common/db/models/expertise.py's ExpertiseClaim) - this pipeline had
# no such versioning at all before.
_CLEAN_PROMPT_VERSION = "gmail-clean-v1"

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


# Rough, deliberately conservative chars-per-token estimate for English
# text - used only to size max_tokens proportionally to input, never for
# any truncation decision itself.
_CHARS_PER_TOKEN_ESTIMATE = 3


async def _clean_content(text: str, *, user_id: uuid.UUID) -> str:
    settings = get_settings().sync
    if len(text) < settings.gmail_content_clean_min_chars:
        return text
    if len(text) > settings.gmail_content_clean_max_chars:
        # Too large to safely round-trip through one completion call: a
        # fixed output cap here previously truncated the response
        # mid-sentence for any email whose cleaned text ran long (real,
        # silent content loss - see gmail_content_clean_max_tokens' history
        # below), and an even larger email risks exceeding a smaller
        # self-hosted model's whole context window. A noisier-but-complete
        # email is safer than a clean-but-cut-off one, so skip cleaning
        # entirely above this size rather than gamble on either failure
        # mode.
        return text
    try:
        cfg = get_data_access_settings().llm
        client = build_client(
            cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=LLMUsage(Feature.GMAIL_CLEAN, user_id),
        )
        # max_tokens sized to the input, not the old fixed constant - the
        # prompt requires copying text verbatim (never generating new
        # text), so cleaned output is at most slightly smaller than input,
        # never meaningfully larger. gmail_content_clean_max_tokens is now
        # a ceiling on that, not the value itself.
        estimated_input_tokens = len(text) // _CHARS_PER_TOKEN_ESTIMATE
        max_tokens = min(settings.gmail_content_clean_max_tokens, estimated_input_tokens + 200)
        cleaned = await asyncio.to_thread(
            client.complete, _CLEAN_SYSTEM_PROMPT, text, max_tokens
        )
        cleaned = cleaned.strip()
        return cleaned or text
    except Exception:
        # Keep the uncleaned text rather than lose the email - but say why.
        logger.warning("email cleaning failed; using the uncleaned text", exc_info=True)
        return text


class GmailProcessor:
    """Normalizes a raw Gmail message into content ready for the graph."""

    async def process(self, raw_item: dict[str, Any], *, user_id: uuid.UUID) -> dict[str, Any]:
        raw_data = raw_item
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

        # Participants go in the text itself, not just metadata - a
        # consumer's extraction can only find "X emailed Y about Z" if X and Y are
        # visible in what it reads.
        header_lines = [f"Subject: {subject}", f"From: {sender}"]
        if recipients:
            header_lines.append(f"To: {recipients}")
        if cc:
            header_lines.append(f"Cc: {cc}")
        # Strip quoted prior-message content before anything else touches
        # the body - see _strip_quoted_content's docstring. Must happen
        # before _clean_content, not after: the cleaning prompt only
        # removes boilerplate, it was never asked to (and shouldn't be
        # trusted to) judge what's a genuine quote versus real content.
        authored_body = _strip_quoted_content(body_text)
        # Clean only the body - headers are already clean structured text,
        # no boilerplate to remove, and there's no reason to risk an LLM
        # call reformatting them. No length cap after this - cleaning is
        # what shrinks the content, not a character cutoff (that risks
        # slicing off a fact partway through, same reasoning as the
        # keyword-search relevance filter using scores instead of caps).
        cleaned_body = await _clean_content(authored_body, user_id=user_id)
        content = "\n".join([*header_lines, "", cleaned_body])

        return {
            'source_id': raw_data.get('id'),
            'content': content,
            'title': f"Email: {subject}" if subject else "Email",
            'timestamp': datetime.now(UTC).isoformat(),
            'metadata': {
                'connector_type': 'gmail',
                'message_id': raw_data.get('id'),
                'thread_id': raw_data.get('thread_id'),
                'sender': sender,
                'recipients': recipients,
                'labels': raw_data.get('labels', []),
                'internal_date': raw_data.get('internal_date'),
                'extractor_model': get_data_access_settings().llm.model,
                'prompt_version': _CLEAN_PROMPT_VERSION,
                'processor_version': _PROCESSOR_VERSION,
            },
        }
