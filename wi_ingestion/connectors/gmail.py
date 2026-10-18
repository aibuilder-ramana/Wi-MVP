"""Gmail connector implementation with generic sync tracking."""
from typing import Any, Dict, List, Optional, AsyncIterator
from datetime import datetime, timedelta, timezone
import asyncio
import logging
import uuid
import re

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from llm_gateway.clients import build_client

from .base import (
    BaseConnector, ConnectorConfig, SyncWindow, RawData,
    ConnectorRegistry, ConnectorConfig as BaseConnectorConfig,
    SyncWindow as BaseSyncWindow, RawData as BaseRawData,
    ConnectorConfig as BaseConnectorConfig
)
from .retry import RateLimiter, call_with_retry
from ..config import get_settings
from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.utils.database import db_manager
from ..processors.gmail import GmailProcessor
from .. import persistence

logger = logging.getLogger("wi_ingestion.connectors.gmail")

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


async def _classify_with_llm(subject: str, snippet: str) -> bool:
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
        client = build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url)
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
    
    def __init__(self, config: ConnectorConfig, sync_state: Optional[Dict[str, Any]] = None):
        # Use the base connector config
        super().__init__(config, sync_state)
        self._service = None
        self._credentials = None
        self._rate_limiter = RateLimiter(config.rate_limit_per_minute)

    async def _call(self, fn, description: str):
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
    
    def _load_connector_config(self):
        """Load Gmail-specific configuration."""
        sync_settings = get_settings().sync
        self.max_results_per_page = self.config.config.get(
            "max_results_per_page", sync_settings.max_results_per_page
        )
        self.max_fetch_days = self.config.config.get("max_fetch_days", 30)
        self.batch_size = self.config.config.get("batch_size", sync_settings.batch_size)
        self.include_spam_trash = self.config.config.get("include_spam_trash", False)
        self.label_filter = self.config.config.get("label_filter", [])
        # Skipped at the Gmail search level (via -category:x in the query
        # string) rather than fetched-then-discarded - Gmail already
        # indexes these tabs server-side, so this costs zero extra API
        # calls and, more importantly, skips the expensive part entirely:
        # the S3 upload + ~20s LLM extraction per message that would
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
    
    @property
    def required_scopes(self) -> List[str]:
        return self.REQUIRED_SCOPES
    
    async def authenticate(self) -> bool:
        """Authenticate and build Gmail service."""
        try:
            google_config = get_data_access_settings().google
            self._credentials = Credentials(
                token=self.config.access_token,
                refresh_token=self.config.refresh_token,
                token_uri="https://oauth2.googleapis.com/token",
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
    
    async def fetch_incremental(
        self,
        window: Optional[SyncWindow] = None
    ) -> AsyncIterator[Dict]:
        """Fetch incremental emails using historyId."""
        if not self._service:
            await self.authenticate()
        
        # Get or calculate sync window
        if window is None:
            window = await self.get_sync_window()
        
        history_id = self.sync_state.last_sync_token

        if not history_id:
            # No checkpoint yet - fetch recent messages, and record where
            # the mailbox is now so the next run can go incremental.
            async for msg in self._fetch_recent_and_checkpoint(window):
                yield msg
            return

        message_ids: List[str] = []
        latest_history_id = None
        page_token = None
        while True:
            try:
                history = await self._call(
                    lambda: self._service.users().history().list(
                        userId='me',
                        startHistoryId=history_id,
                        historyTypes=['messageAdded'],
                        pageToken=page_token,
                    ).execute(),
                    "gmail history.list",
                )
            except HttpError as e:
                if e.resp is not None and e.resp.status in (404, 410):
                    # historyId too old/invalid - Google's only recovery path is
                    # a fresh fetch, not a retry.
                    async for msg in self._fetch_recent_and_checkpoint(window):
                        yield msg
                    return
                # A genuine failure (rate limit exhausted, permission error,
                # etc.) - propagate so sync_connector marks this attempt
                # failed and leaves the checkpoint untouched, instead of
                # silently degrading to a partial fallback fetch.
                raise

            for record in history.get('history', []):
                for added in record.get('messagesAdded', []):
                    message = added['message']
                    if message['id'] not in message_ids and self._wanted_labels(message.get('labelIds', [])):
                        message_ids.append(message['id'])
            latest_history_id = history.get('historyId', latest_history_id)
            # Every page has to be read before the checkpoint moves -
            # advancing it after only the first page would skip the rest
            # for good.
            page_token = history.get('nextPageToken')
            if not page_token:
                break

        already_ingested = await self._already_ingested_ids(message_ids)
        for msg_id in message_ids:
            if msg_id in already_ingested:
                continue
            raw_data = await self._fetch_message(msg_id)
            if raw_data:
                yield raw_data

        if latest_history_id:
            self.sync_state.update_sync_token(latest_history_id)

    def _wanted_labels(self, label_ids: List[str]) -> bool:
        """history.list has no search query, so the same exclusions the
        messages.list paths apply via their query (spam/trash, excluded
        category tabs) are applied here from each message's labels instead.
        """
        labels = set(label_ids)
        if not self.include_spam_trash and labels & {"SPAM", "TRASH"}:
            return False
        return not labels & {f"CATEGORY_{c.upper()}" for c in self.exclude_categories}

    async def _current_history_id(self) -> str:
        profile = await self._call(
            lambda: self._service.users().getProfile(userId='me').execute(),
            "gmail users.getProfile",
        )
        return profile['historyId']

    async def _fetch_recent_and_checkpoint(self, window: SyncWindow) -> AsyncIterator[Dict]:
        """The no-usable-checkpoint path. The mailbox's historyId is read
        before fetching, not after, so anything arriving mid-fetch is
        still picked up by the next incremental run (already-ingested
        messages are skipped then, so overlap costs nothing).
        """
        checkpoint = await self._current_history_id()
        async for msg in self._fetch_recent_messages(window):
            yield msg
        self.sync_state.update_sync_token(checkpoint)

    async def fetch_full(
        self,
        window: SyncWindow
    ) -> AsyncIterator[Dict]:
        """Fetch all messages within a time window (for initial sync),
        newest first.

        window is required - the caller (pipeline.run_full_sync) always
        has an explicit one from the job message, so there's no "now" for
        this connector to fall back to computing itself.

        Gmail's messages.list has no orderBy parameter, and its results are
        NOT reliably date-sorted either way (verified empirically against a
        real account - consecutive internalDate values were neither
        ascending nor descending). To still process newest-to-oldest, this
        walks the window in descending one-day slices instead of a single
        query spanning the whole range - guarantees day-level newest-first
        ordering; within a single day, order is still whatever the API
        happens to return.
        """
        if not self._service:
            await self.authenticate()
        # Read before fetching (see _fetch_recent_and_checkpoint) - a full
        # sync is the usual first run, so without this a new connection
        # would never get a checkpoint to go incremental from.
        checkpoint = await self._current_history_id()

        day_end = window.end
        while day_end > window.start:
            day_start = max(day_end - timedelta(days=1), window.start)
            query = f"after:{int(day_start.timestamp())} before:{int(day_end.timestamp())} {self._category_exclusion()}".strip()
            page_token = None

            while True:
                results = await self._call(
                    lambda: self._service.users().messages().list(
                        userId='me',
                        q=query,
                        maxResults=self.max_results_per_page,
                        pageToken=page_token
                    ).execute(),
                    "gmail messages.list",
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

            day_end = day_start

        self.sync_state.update_sync_token(checkpoint)
    
    async def fetch_range(
        self,
        start: datetime,
        end: datetime,
        page_token: Optional[str] = None
    ) -> AsyncIterator[Dict]:
        """Fetch messages for a specific time range."""
        window = SyncWindow(start=start, end=end, page_token=page_token)
        async for msg in self.fetch_full(window):
            yield msg
    
    async def _fetch_recent_messages(
        self,
        window: SyncWindow,
        max_results: Optional[int] = None
    ) -> AsyncIterator[Dict]:
        """Fetch recent messages as fallback."""
        max_results = max_results or self.max_results_per_page

        query = f"after:{int(window.start.timestamp())} before:{int(window.end.timestamp())} {self._category_exclusion()}".strip()

        results = await self._call(
            lambda: self._service.users().messages().list(
                userId='me',
                q=query,
                maxResults=max_results,
                labelIds=['INBOX'] if not self.include_spam_trash else None
            ).execute(),
            "gmail messages.list (fallback)",
        )

        page_ids = [msg['id'] for msg in results.get('messages', [])]
        already_ingested = await self._already_ingested_ids(page_ids)
        for msg_id in page_ids:
            if msg_id in already_ingested:
                continue
            raw_data = await self._fetch_message(msg_id)
            if raw_data:
                yield raw_data

    async def _already_ingested_ids(self, message_ids: List[str]) -> set:
        """Message IDs already fully graphed for this connection - safe to
        skip re-fetching (not just re-processing) entirely, since Gmail
        messages are immutable once received. Uses only the message IDs
        messages.list already returned - no extra Gmail API call or scope.
        """
        async with db_manager.session() as session:
            return await persistence.get_fully_ingested_gmail_message_ids(
                session, self.config.connection_id, message_ids,
            )

    async def _fetch_message(self, msg_id: str) -> Optional[Dict]:
        """Fetch a single message by ID.

        Returns None if the message was deleted between being listed and
        being fetched here - a normal race, not a failure. Any other
        error (rate limit exhausted, permission revoked, ...) propagates
        so the sync is correctly marked failed instead of silently
        dropping the message forever.
        """
        try:
            msg = await self._call(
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
            is_noise = await _classify_with_llm(parsed.get('subject', ''), parsed.get('snippet', ''))
            if is_noise:
                logger.debug("gmail message %s classified as noise", msg_id)
                # Tagged, not dropped - process_and_ingest skips the
                # S3/LLM cost but still records it (status=SKIPPED), since
                # a wrong call here should be visible and correctable,
                # not silent permanent data loss.
                parsed['skip_reason'] = 'noise'
        return parsed
    
    def _parse_message(self, msg: Dict) -> Dict:
        """Parse Gmail message into structured format."""
        payload = msg.get('payload', {})
        headers = payload.get('headers', [])
        
        # Extract headers
        headers_dict = {h['name']: h['value'] for h in headers}
        
        # Extract body
        body_text = ''
        body_html = ''
        
        def extract_body(part):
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
        
        # Get thread ID
        thread_id = msg.get('threadId', '')
        
        # Parse internal date - internalDate is a UTC epoch-ms timestamp,
        # so this must stay timezone-aware (naive fromtimestamp() would
        # silently convert it to the host's local time instead).
        internal_date = datetime.fromtimestamp(
            int(msg.get('internalDate', 0)) / 1000, tz=timezone.utc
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
    
    async def get_sync_state(self) -> Dict[str, Any]:
        """Get current sync state for persistence."""
        return self.get_sync_state_for_persistence()
    
    async def set_sync_state(self, state: Dict[str, Any]) -> None:
        """Set sync state from persisted data."""
        self.sync_state = SyncStateTracker.from_dict(state)
    
    async def test_connection(self) -> bool:
        """Test if the connector is working."""
        try:
            if not self._service:
                await self.authenticate()
            profile = self._service.users().getProfile(userId='me').execute()
            return 'emailAddress' in profile
        except:
            return False


# Register the connector, its processor, and its persist function together -
# this is the one place SyncRunner and sync/connections.py look up to learn
# how to handle "gmail", so adding a new connector never means touching them.
ConnectorRegistry.register(
    "gmail",
    GmailConnector,
    processor=GmailProcessor(),
    persist_fn=persistence.persist_gmail_message,
)