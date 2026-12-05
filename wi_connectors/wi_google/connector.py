"""Gmail connector implementation with generic sync tracking."""
import asyncio
import functools
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, AsyncIterator, NotRequired, TypedDict

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from llm_gateway.clients import build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.session import db_manager
from wi_connectors.config import get_settings
from wi_connectors.core import persistence, sources
from wi_connectors.core.connector import BaseConnector, ConnectorConfig
from wi_connectors.core.retry import RateLimiter, call_with_retry
from wi_connectors.core.sources import Source
from wi_connectors.wi_google.processor import GmailProcessor

logger = logging.getLogger("wi_connectors.wi_google.connector")

# A Gmail API JSON response (messages.get / list, history.list,
# getProfile) or one MIME part of a message - googleapiclient is untyped
# and these are read key by key, so they stay plain dicts.
GmailApiResponse = dict[str, Any]

# One message as _parse_message flattens it: the raw item this connector
# yields to the sync, read by GmailProcessor.process and
# persistence.gmail_identity. Functional syntax because of the "from" key.
ParsedGmailMessage = TypedDict(
    "ParsedGmailMessage",
    {
        "id": str,
        "thread_id": str,
        "history_id": str,
        "subject": str,
        "from": str,
        "to": str,
        "cc": str,
        "date": str,
        "body_text": str,
        "body_html": str,
        "labels": list[str],
        "internal_date": str,  # ISO 8601, UTC
        "snippet": str,
        "raw_payload": GmailApiResponse,
        # Set by the noise filter; the sync logs the item as SKIPPED.
        "skip_reason": NotRequired[str],
    },
)

_NOISE_CLASSIFY_SYSTEM_PROMPT = (
    "A personal assistant is deciding whether to skip an email instead of "
    "reading it. Judge this directly from the actual content - do not "
    "rely on surface wording like \"do not reply\" or \"alert\" alone, "
    "since real transactional email (a bank alert, a bill, a receipt) "
    "uses that same boilerplate too.\n\n"
    "Does this email contain a real fact specific to this person - an "
    "amount, a date, an account, an order, an appointment, something they "
    "might later ask about - or is it genuinely just marketing, a "
    "newsletter/digest with no personal action, or low-value automated "
    "noise (an OTP code, a delivery-tracking bot, unsubscribe-only "
    "content) with nothing personal in it?\n\n"
    "Reply with exactly one word: SKIP (genuinely noise, safe to ignore) "
    "or KEEP (contains something real, worth keeping)."
)


async def _classify_with_llm(subject: str, snippet: str, *, user_id: uuid.UUID) -> bool:
    """One direct LLM call per email deciding skip vs. keep - replaces an
    earlier keyword-list-then-confirm design after live data proved the
    keyword step itself unreliable in both directions (missed real noise
    it had no term for, and flagged genuine transactional email that
    shares boilerplate phrasing with actual noise - see git history for
    the removed noise_filter.py). Asking the LLM directly, every time,
    trades a small LLM call on every email for not depending on a
    hardcoded word list's judgment at all. Defaults to NOT skipping
    (keep) on any failure - the whole point of this check is protecting
    against losing real data, so an LLM error must never itself cause a
    skip.
    """
    try:
        cfg = get_data_access_settings().llm
        client = build_client(
            cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=LLMUsage(Feature.GMAIL_FILTER, user_id),
        )
        prompt = f"Subject: {subject}\n\n{snippet}"
        result = await asyncio.to_thread(
            client.complete, _NOISE_CLASSIFY_SYSTEM_PROMPT, prompt, 10,
        )
        return result.strip().upper().startswith("SKIP")
    except Exception:
        logger.exception("noise classification LLM call failed - defaulting to keep")
        return False


class GmailConnector(BaseConnector):
    """Gmail connector for fetching emails with generic sync tracking."""

    CONNECTOR_TYPE = "gmail"
    # gmail.readonly alone - it already covers everything gmail.metadata
    # would (metadata is an alternative to content access, not an addition
    # to it; requesting both is a documented Google review anti-pattern).
    # The "avoid unnecessary full-content fetches" goal this used to be
    # justified by is handled instead by _skip_already_ingested() below,
    # a local DB dedup check that needs no extra scope at all.
    #
    # gmail.modify added 2026-09 (new connections now request it instead of
    # gmail.readonly, ahead of write-capable use cases) - readonly kept
    # here too so an already-granted connection's scope still matches and
    # this connector keeps getting initialized without forcing a reconnect.
    # This connector itself still only reads.
    REQUIRED_SCOPES = [
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.modify",
    ]
    
    def __init__(self, config: ConnectorConfig, sync_state: dict[str, Any] | None = None):
        # Use the base connector config
        super().__init__(config, sync_state)
        self._service: Any = None
        self._credentials: Any = None
        self._rate_limiter = RateLimiter(config.rate_limit_per_minute)

    async def _call_google_api(self, fn: Callable[[], GmailApiResponse], description: str) -> GmailApiResponse:
        """Run one blocking `.execute()`-style Google API call through the
        shared retry/rate-limit wrapper - see retry.py. Every direct call
        to self._service below goes through this instead of calling
        .execute() itself.
        """
        return await call_with_retry(
            fn,
            max_retries=self.config.max_retries,
            backoff_base=self.config.retry_backoff_base,
            max_backoff=self.config.retry_max_backoff,
            rate_limiter=self._rate_limiter,
            description=description,
            service=self.CONNECTOR_TYPE,
        )
    
    def _load_connector_config(self) -> None:
        """Load Gmail-specific configuration."""
        sync_settings = get_settings().sync
        self.max_results_per_page = self.config.config.get(
            "max_results_per_page", sync_settings.max_results_per_page
        )
        self.catchup_days = self.config.config.get(
            "catchup_days", get_data_access_settings().ingestion.gmail_catchup_days
        )
        self.batch_size = self.config.config.get("batch_size", sync_settings.batch_size)
        self.include_spam_trash = self.config.config.get("include_spam_trash", False)
        self.label_filter = self.config.config.get("label_filter", [])
        # Skipped at the Gmail search level (via -category:x in the query
        # string) rather than fetched-then-discarded - Gmail already
        # indexes these tabs server-side, so this costs zero extra API
        # calls and, more importantly, skips the expensive part entirely:
        # the ~20s LLM extraction per message that would
        # otherwise run on marketing/social content nobody's going to ask
        # Wi about. "social" and "promotions" excluded by default
        # (SYNC_EXCLUDE_GMAIL_CATEGORIES, see config); "updates" and
        # "forums" stay in, since real transactional mail (order
        # confirmations, bank alerts) lives in "updates" too - see
        # persistence's own Zomato/HDFC emails, both CATEGORY_UPDATES.
        self.exclude_categories = self.config.config.get(
            "exclude_categories", sync_settings.exclude_gmail_categories_list
        )
        # Post-fetch LLM noise classification (see _classify_with_llm
        # below) - catches promotional/newsletter/low-value-automated
        # mail the category exclusion above misses (e.g. an OTP email in
        # Inbox).
        self.enable_noise_filter = self.config.config.get(
            "enable_noise_filter", sync_settings.enable_gmail_noise_filter
        )

    def _category_exclusion(self) -> str:
        return " ".join(f"-category:{c}" for c in self.exclude_categories)
    
    @property
    def connector_type(self) -> str:
        return self.CONNECTOR_TYPE
    
    async def authenticate(self) -> bool:
        """Authenticate and build Gmail service."""
        try:
            google_config = get_data_access_settings().google
            self._credentials = Credentials(
                token=self.config.access_token,
                refresh_token=self.config.refresh_token,
                token_uri="https://oauth2.googleapis.com/token",  # noqa: S106 - a public endpoint URL, not a secret
                client_id=google_config.client_id,
                client_secret=google_config.client_secret,
                scopes=self.config.scopes
            )
            
            if self._credentials.expired and self._credentials.refresh_token:
                self._credentials.refresh(Request())
                # Note: The caller should update the stored access token
            
            self._service = build('gmail', 'v1', credentials=self._credentials, cache_discovery=False)
            return True
        except Exception:
            logger.exception("Gmail authentication failed")
            return False
    
    async def fetch_new_items_since_checkpoint(self) -> AsyncIterator[ParsedGmailMessage]:
        """Fetch emails added since the stored historyId (history.list).

        With no checkpoint (first connect) or one Gmail rejects as too old,
        falls back to _catch_up_and_reset_checkpoint: the last
        INGESTION_GMAIL_CATCHUP_DAYS of mail, then resume from now.
        """
        if not self._service:
            await self.authenticate()

        history_id = self.sync_state.last_sync_token

        added = await self._added_since(history_id) if history_id else None
        if added is None:
            async for msg in self._catch_up_and_reset_checkpoint():
                yield msg
            return
        message_ids, latest_history_id = added

        already_ingested = await self._already_ingested_ids(message_ids)
        for msg_id in message_ids:
            if msg_id in already_ingested:
                continue
            raw_data = await self._fetch_message(msg_id)
            if raw_data:
                yield raw_data

        if latest_history_id:
            self.sync_state.update_sync_token(latest_history_id)

    async def _added_since(self, history_id: str) -> tuple[list[str], str | None] | None:
        """The wanted message ids added since `history_id` (every page) and
        the newest historyId seen - or None when Gmail says the historyId is
        too old/invalid, so the caller must catch up instead."""
        message_ids: list[str] = []
        latest_history_id: str | None = None
        page_token: str | None = None
        while True:
            try:
                history = await self._call_google_api(
                    functools.partial(self._history_page, history_id, page_token),
                    "gmail history.list",
                )
            except HttpError as e:
                if e.resp is not None and e.resp.status in (404, 410):
                    # historyId too old/invalid - Google's only recovery path is
                    # a fresh fetch, not a retry.
                    logger.warning(
                        "gmail history expired for connection=%s - catching up last %d day(s)",
                        self.config.connection_id, self.catchup_days,
                    )
                    return None
                # A genuine failure (rate limit exhausted, permission error,
                # etc.) - propagate so sync_connector marks this attempt
                # failed and leaves the checkpoint untouched, instead of
                # silently degrading to a partial fallback fetch.
                raise

            self._collect_added(history, message_ids)
            latest_history_id = history.get('historyId', latest_history_id)
            # Every page has to be read before the checkpoint moves -
            # advancing it after only the first page would skip the rest
            # for good.
            page_token = history.get('nextPageToken')
            if not page_token:
                return message_ids, latest_history_id

    def _collect_added(self, history: dict[str, Any], message_ids: list[str]) -> None:
        """Appends one history page's added, wanted messages (each id once, in order)."""
        for record in history.get('history', []):
            for added in record.get('messagesAdded', []):
                message = added['message']
                if message['id'] not in message_ids and self._wanted_labels(message.get('labelIds', [])):
                    message_ids.append(message['id'])

    def _history_page(self, history_id: str, page_token: str | None) -> dict[str, Any]:
        """One users.history.list page (blocking; run via _call_google_api)."""
        page: dict[str, Any] = self._service.users().history().list(
            userId='me',
            startHistoryId=history_id,
            historyTypes=['messageAdded'],
            pageToken=page_token,
        ).execute()
        return page

    def _messages_page(self, query: str, page_token: str | None) -> dict[str, Any]:
        """One users.messages.list page for the catch-up window (blocking)."""
        page: dict[str, Any] = self._service.users().messages().list(
            userId='me',
            q=query,
            maxResults=self.max_results_per_page,
            labelIds=['INBOX'] if not self.include_spam_trash else None,
            pageToken=page_token,
        ).execute()
        return page

    def _wanted_labels(self, label_ids: list[str]) -> bool:
        """history.list has no search query, so the same exclusions the
        messages.list paths apply via their query (spam/trash, excluded
        category tabs) are applied here from each message's labels instead.
        """
        labels = set(label_ids)
        if not self.include_spam_trash and labels & {"SPAM", "TRASH"}:
            return False
        return not labels & {f"CATEGORY_{c.upper()}" for c in self.exclude_categories}

    async def _current_history_id(self) -> str:
        profile = await self._call_google_api(
            lambda: self._service.users().getProfile(userId='me').execute(),
            "gmail users.getProfile",
        )
        history_id: str = profile['historyId']
        return history_id

    async def _catch_up_and_reset_checkpoint(self) -> AsyncIterator[ParsedGmailMessage]:
        """The no-usable-checkpoint path: fetch the last catchup_days of
        mail, then checkpoint at the mailbox's current historyId. That
        historyId is read before fetching, not after, so anything arriving
        mid-fetch is still picked up by the next incremental run
        (already-ingested messages are skipped, so overlap costs nothing).
        """
        checkpoint = await self._current_history_id()
        end = datetime.now(UTC)
        start = end - timedelta(days=self.catchup_days)
        async for msg in self._fetch_messages_in_window(start, end):
            yield msg
        self.sync_state.update_sync_token(checkpoint)

    async def _fetch_messages_in_window(self, start: datetime, end: datetime) -> AsyncIterator[ParsedGmailMessage]:
        """Every Inbox message in [start, end) via messages.list's date
        query, all pages, skipping ones already ingested."""
        query = f"after:{int(start.timestamp())} before:{int(end.timestamp())} {self._category_exclusion()}".strip()
        page_token: str | None = None
        while True:
            results = await self._call_google_api(
                functools.partial(self._messages_page, query, page_token),
                "gmail messages.list (catch-up)",
            )

            page_ids = [msg['id'] for msg in results.get('messages', [])]
            already_ingested = await self._already_ingested_ids(page_ids)
            for msg_id in page_ids:
                if msg_id in already_ingested:
                    continue
                raw_data = await self._fetch_message(msg_id)
                if raw_data:
                    yield raw_data

            page_token = results.get('nextPageToken')
            if not page_token:
                break

    async def _already_ingested_ids(self, message_ids: list[str]) -> set[str]:
        """Message IDs already recorded for this connection - safe to
        skip re-fetching (not just re-processing) entirely, since Gmail
        messages are immutable once received. Uses only the message IDs
        messages.list already returned - no extra Gmail API call or scope.
        """
        async with db_manager.session() as session:
            return await persistence.get_recorded_gmail_message_ids(
                session, self.config.connection_id, message_ids,
            )

    async def _fetch_message(self, msg_id: str) -> ParsedGmailMessage | None:
        """Fetch a single message by ID.

        Returns None if the message was deleted between being listed and
        being fetched here - a normal race, not a failure. Any other
        error (rate limit exhausted, permission revoked, ...) propagates
        so the sync is correctly marked failed instead of silently
        dropping the message forever.
        """
        try:
            msg = await self._call_google_api(
                lambda: self._service.users().messages().get(
                    userId='me',
                    id=msg_id,
                    format='full'
                ).execute(),
                f"gmail messages.get({msg_id})",
            )
        except HttpError as e:
            if e.resp is not None and e.resp.status == 404:
                return None
            raise
        parsed = self._parse_message(msg)
        if self.enable_noise_filter:
            is_noise = await _classify_with_llm(
                parsed.get('subject', ''), parsed.get('snippet', ''), user_id=self.config.user_id,
            )
            if is_noise:
                logger.debug("gmail message %s classified as noise", msg_id)
                # Tagged, not dropped - process_and_ingest skips the
                # LLM cost but still records it (status=SKIPPED), since
                # a wrong call here should be visible and correctable,
                # not silent permanent data loss.
                parsed['skip_reason'] = 'noise'
        return parsed
    
    def _parse_message(self, msg: GmailApiResponse) -> ParsedGmailMessage:
        """Parse Gmail message into structured format."""
        payload = msg.get('payload', {})
        headers = payload.get('headers', [])
        
        # Extract headers
        headers_dict = {h['name']: h['value'] for h in headers}
        
        # Extract body
        body_text = ''
        body_html = ''
        
        def extract_body(part: GmailApiResponse) -> None:
            nonlocal body_text, body_html
            if part.get('mimeType') == 'text/plain':
                data = part.get('body', {}).get('data', '')
                if data:
                    import base64
                    body_text = base64.urlsafe_b64decode(data).decode('utf-8', errors='ignore')
            elif part.get('mimeType') == 'text/html':
                data = part.get('body', {}).get('data', '')
                if data:
                    import base64
                    body_html = base64.urlsafe_b64decode(data).decode('utf-8', errors='ignore')
            elif 'parts' in part:
                for subpart in part['parts']:
                    extract_body(subpart)
        
        extract_body(payload)
        
        # Get labels
        labels = msg.get('labelIds', [])
        
        # Parse internal date - internalDate is a UTC epoch-ms timestamp,
        # so this must stay timezone-aware (naive fromtimestamp() would
        # silently convert it to the host's local time instead).
        internal_date = datetime.fromtimestamp(
            int(msg.get('internalDate', 0)) / 1000, tz=UTC
        )
        
        return {
            'id': msg['id'],
            'thread_id': msg.get('threadId', ''),
            'history_id': msg.get('historyId', ''),
            'subject': headers_dict.get('Subject', ''),
            'from': headers_dict.get('From', ''),
            'to': headers_dict.get('To', ''),
            'cc': headers_dict.get('Cc', ''),
            'date': headers_dict.get('Date', ''),
            'body_text': body_text,
            'body_html': body_html,
            'labels': labels,
            'internal_date': internal_date.isoformat(),
            'snippet': msg.get('snippet', ''),
            'raw_payload': msg
        }
    
    async def get_sync_state(self) -> dict[str, Any]:
        """Get current sync state for persistence."""
        return self.get_sync_state_for_persistence()




# Register "gmail" as a source (core/sources.py).
sources.register(Source("gmail", GmailConnector, GmailProcessor(), persistence.gmail_identity))
