"""Google Calendar connector: the user's primary calendar, by syncToken.

First sync (no token yet, or Google rejected the old one with 410): list
every event once to get a syncToken, but only pass on events changed in
the last INGESTION_GMAIL_CATCHUP_DAYS - the same catch-up window as Gmail,
so connecting doesn't flood consumers with years of old meetings.

After that, each push runs events.list(syncToken=...), which returns only
what changed since (new, edited, and cancelled/deleted events). Every one
of them is passed on; core/ingest.py skips any whose text didn't change.
"""
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, AsyncIterator

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from wi_common.config import get_settings as get_data_access_settings
from wi_connectors.core import persistence, sources
from wi_connectors.core.connector import BaseConnector, ConnectorConfig
from wi_connectors.core.retry import RateLimiter, call_with_retry
from wi_connectors.core.sources import Source

from .calendar_processor import CalendarProcessor

logger = logging.getLogger("wi_connectors.wi_google.calendar_connector")

CALENDAR_ID = "primary"
_PAGE_SIZE = 250
# Not worth sending to anyone: Google's own working-location markers and
# the contacts' birthday calendar entries.
_SKIPPED_EVENT_TYPES = {"workingLocation", "birthday"}


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class CalendarConnector(BaseConnector):
    CONNECTOR_TYPE = "calendar"
    # Any scope that can read events. New connections ask for
    # .../auth/calendar (wi_common.google.oauth.SCOPES).
    REQUIRED_SCOPES = [
        "https://www.googleapis.com/auth/calendar",
        "https://www.googleapis.com/auth/calendar.readonly",
        "https://www.googleapis.com/auth/calendar.events",
        "https://www.googleapis.com/auth/calendar.events.readonly",
    ]

    def __init__(self, config: ConnectorConfig, sync_state: dict[str, Any] | None = None):
        super().__init__(config, sync_state)
        self._rate_limiter = RateLimiter(config.rate_limit_per_minute)
        self.catchup_days = self.config.config.get(
            "catchup_days", get_data_access_settings().ingestion.gmail_catchup_days
        )

    @property
    def connector_type(self) -> str:
        return self.CONNECTOR_TYPE

    async def authenticate(self) -> bool:
        try:
            google_config = get_data_access_settings().google
            credentials = Credentials(
                token=self.config.access_token,
                refresh_token=self.config.refresh_token,
                token_uri="https://oauth2.googleapis.com/token",  # noqa: S106 - a public endpoint URL, not a secret
                client_id=google_config.client_id,
                client_secret=google_config.client_secret,
                scopes=self.config.scopes,
            )
            if credentials.expired and credentials.refresh_token:
                credentials.refresh(Request())
            self._service = build("calendar", "v3", credentials=credentials, cache_discovery=False)
            return True
        except Exception:
            logger.exception("Calendar authentication failed")
            return False

    async def _list_page(self, sync_token: str | None, page_token: str | None) -> dict[str, Any]:
        # Only parameters that are allowed alongside syncToken, and the same
        # on every request, as Google requires.
        params: dict[str, Any] = {"calendarId": CALENDAR_ID, "maxResults": _PAGE_SIZE}
        if page_token:
            params["pageToken"] = page_token
        elif sync_token:
            params["syncToken"] = sync_token
        return await call_with_retry(
            lambda: self._service.events().list(**params).execute(),
            max_retries=self.config.max_retries,
            backoff_base=self.config.retry_backoff_base,
            max_backoff=self.config.retry_max_backoff,
            rate_limiter=self._rate_limiter,
            description="calendar events.list",
            service=self.CONNECTOR_TYPE,
        )

    async def _changes(
        self, sync_token: str | None, first: dict[str, Any] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Every event the listing returns, all pages; the new syncToken is
        stored only once the last page has been read."""
        page = first if first is not None else await self._list_page(sync_token, None)
        while True:
            for event in page.get("items", []):
                yield event
            page_token = page.get("nextPageToken")
            if not page_token:
                if page.get("nextSyncToken"):
                    self.sync_state.update_sync_token(page["nextSyncToken"])
                return
            page = await self._list_page(sync_token, page_token)

    def _wanted(self, event: dict[str, Any], changed_since: datetime | None) -> bool:
        if event.get("eventType") in _SKIPPED_EVENT_TYPES:
            return False
        if changed_since is None:
            return True
        updated = _parse_time(event.get("updated"))
        return updated is not None and updated >= changed_since and event.get("status") != "cancelled"

    async def fetch_new_items_since_checkpoint(self) -> AsyncIterator[dict[str, Any]]:
        if not self._service:
            await self.authenticate()

        sync_token = self.sync_state.last_sync_token
        if sync_token:
            try:
                first = await self._list_page(sync_token, None)
            except HttpError as error:
                if error.resp is None or error.resp.status != 410:
                    raise
                logger.warning(
                    "calendar sync token expired for connection=%s - catching up last %d day(s)",
                    self.config.connection_id, self.catchup_days,
                )
            else:
                async for event in self._changes(sync_token, first):
                    if self._wanted(event, None):
                        yield self._tag(event)
                return

        changed_since = datetime.now(UTC) - timedelta(days=self.catchup_days)
        async for event in self._changes(None):
            if self._wanted(event, changed_since):
                yield self._tag(event)

    @staticmethod
    def _tag(event: dict[str, Any]) -> dict[str, Any]:
        return {**event, "calendar_id": CALENDAR_ID}

    async def get_sync_state(self) -> dict[str, Any]:
        return self.get_sync_state_for_persistence()


# Register "calendar" as a source (core/sources.py).
sources.register(Source("calendar", CalendarConnector, CalendarProcessor(), persistence.calendar_identity))
