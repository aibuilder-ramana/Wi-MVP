"""Calendar connector implementation with generic sync tracking."""
import logging
from typing import Any, Dict, List, Optional, AsyncIterator
from datetime import datetime
import uuid
import re

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request

from .base import (
    BaseConnector, ConnectorConfig, SyncWindow, RawData,
    ConnectorRegistry, ConnectorConfig as BaseConnectorConfig,
    SyncWindow as BaseSyncWindow, RawData as BaseRawData,
    ConnectorConfig as BaseConnectorConfig
)
from .retry import RateLimiter, call_with_retry
from wi_data_access.config import get_settings as get_data_access_settings
from ..processors.calendar import CalendarProcessor
from .. import persistence

logger = logging.getLogger("wi_ingestion.connectors.calendar")


class CalendarConnector(BaseConnector):
    """Google Calendar connector with generic sync tracking."""
    
    CONNECTOR_TYPE = "calendar"
    # calendar.calendarlist.readonly (not the broader calendar.readonly)
    # for _get_calendars()'s calendarList().list() call.
    #
    # The broad "calendar" scope added 2026-09 (new connections now request
    # it instead of the two narrow ones, ahead of write-capable use cases)
    # - the narrow scopes kept here too so an already-granted connection's
    # scope still matches and this connector keeps getting initialized
    # without forcing a reconnect. This connector itself still only reads.
    REQUIRED_SCOPES = [
        "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
        "https://www.googleapis.com/auth/calendar.events.readonly",
        "https://www.googleapis.com/auth/calendar",
    ]
    
    def __init__(self, config: ConnectorConfig, sync_state: Optional[Dict[str, Any]] = None):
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
        """Load Calendar-specific configuration."""
        self.max_results_per_page = self.config.config.get("max_results_per_page", 250)
        self.max_fetch_days = self.config.config.get("max_fetch_days", 365)
        self.batch_size = self.config.config.get("batch_size", 50)
        self.calendar_ids = self.config.config.get("calendar_ids", [])  # Empty = all calendars
        self.exclude_cancelled = self.config.config.get("exclude_cancelled", True)
    
    @property
    def connector_type(self) -> str:
        return self.CONNECTOR_TYPE
    
    @property
    def required_scopes(self) -> List[str]:
        return self.REQUIRED_SCOPES
    
    async def authenticate(self) -> bool:
        """Authenticate and build Calendar service."""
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
                self.config.access_token = self._credentials.token
            
            self._service = build('calendar', 'v3', credentials=self._credentials, cache_discovery=False)
            return True
        except Exception:
            logger.exception("Calendar authentication failed")
            return False
    
    async def fetch_incremental(
        self,
        window: Optional[SyncWindow] = None
    ) -> AsyncIterator[Dict]:
        """Fetch incremental events using syncToken."""
        if not self._service:
            await self.authenticate()
        
        if window is None:
            window = await self.get_sync_window()
        
        # Get calendars to sync
        calendars = await self._get_calendars()
        
        for calendar in calendars:
            calendar_id = calendar['id']
            sync_token = self.sync_state.last_sync_token

            try:
                events = await self._call(
                    lambda: self._service.events().list(
                        calendarId=calendar_id,
                        syncToken=sync_token,
                        showDeleted=True,
                        singleEvents=True,
                        orderBy='startTime'
                    ).execute(),
                    f"calendar events.list({calendar_id})",
                )
            except HttpError as e:
                if e.resp is not None and e.resp.status in (404, 410):
                    # syncToken expired/invalid - Google's only recovery
                    # path is a fresh time-based fetch, not a retry.
                    async for event in self._fetch_recent_events(calendar_id, window):
                        yield event
                    continue
                # A genuine failure - propagate so sync_connector marks
                # this attempt failed instead of silently degrading to a
                # partial fallback fetch.
                raise

            for event in events.get('items', []):
                if self.exclude_cancelled and event.get('status') == 'cancelled':
                    continue
                raw_data = self._parse_event(event, calendar_id)
                if raw_data:
                    yield raw_data

            if 'nextSyncToken' in events:
                self.sync_state.update_sync_token(events['nextSyncToken'])
    
    async def fetch_full(
        self,
        window: SyncWindow
    ) -> AsyncIterator[Dict]:
        """Fetch all events within a time window (for initial sync).

        window is required - the caller (pipeline.run_full_sync) always
        has an explicit one from the job message, so there's no "now" for
        this connector to fall back to computing itself.
        """
        calendars = await self._get_calendars()
        
        for calendar in calendars:
            async for event in self._fetch_all_events(calendar['id'], window):
                yield event
    
    async def fetch_range(
        self,
        start: datetime,
        end: datetime,
        page_token: Optional[str] = None
    ) -> AsyncIterator[Dict]:
        """Fetch events for a specific time range."""
        window = SyncWindow(start=start, end=end, page_token=page_token)
        async for event in self.fetch_full(window):
            yield event
    
    async def _get_calendars(self) -> List[Dict]:
        """Get list of calendars to sync.

        Falls back to just the primary calendar if listing calendars
        itself fails (after retries) - a reasonable degraded mode, not a
        silent data loss, since primary is what most users care about.
        """
        try:
            calendar_list = await self._call(
                lambda: self._service.calendarList().list().execute(),
                "calendar calendarList.list",
            )
        except HttpError:
            return [{'id': 'primary', 'name': 'Primary', 'primary': True}]

        calendars = []
        for cal in calendar_list.get('items', []):
            # Filter by configured calendar IDs if specified
            if self.calendar_ids and cal['id'] not in self.calendar_ids:
                continue
            if cal.get('selected', True):  # Only sync selected calendars
                calendars.append({
                    'id': cal['id'],
                    'name': cal.get('summary', ''),
                    'primary': cal.get('primary', False)
                })
        return calendars

    async def _fetch_recent_events(self, calendar_id: str, window: SyncWindow) -> AsyncIterator[Dict]:
        """Fetch recent events as fallback, newest first (see
        _fetch_all_events for why this reverses the API's ascending-only
        orderBy instead of using it directly)."""
        # window.start/end are already timezone-aware UTC datetimes
        # (see orchestration/pipeline.py) - .isoformat() on those already
        # ends in "+00:00", a valid RFC3339 UTC designator Google's
        # Calendar API accepts. Appending a literal "Z" on top of that (the
        # old code here) produced "...+00:00Z", which isn't valid RFC3339
        # at all, and Google rejected every such request with a 400 - this
        # broke every full sync and every sync-token-expiry recovery,
        # regardless of the OAuth credential bug fixed separately in
        # authenticate().
        time_min = window.start.isoformat()
        time_max = window.end.isoformat()

        events_result = await self._call(
            lambda: self._service.events().list(
                calendarId=calendar_id,
                timeMin=time_min,
                timeMax=time_max,
                maxResults=self.max_results_per_page,
                singleEvents=True,
                orderBy='startTime'
            ).execute(),
            f"calendar events.list (fallback, {calendar_id})",
        )

        for event in reversed(events_result.get('items', [])):
            if self.exclude_cancelled and event.get('status') == 'cancelled':
                continue
            yield self._parse_event(event, calendar_id)

    async def _fetch_all_events(self, calendar_id: str, window: SyncWindow) -> AsyncIterator[Dict]:
        """Fetch all events for a calendar within time window, newest first.

        The Calendar API's orderBy only supports ascending 'startTime' -
        there's no native descending option - so this fetches every page in
        the window (ascending), buffers them, and yields in reverse. Full
        syncs cover a bounded window (INGESTION_DEFAULT_FULL_SYNC_DAYS by
        default), so the event count here is small enough that buffering
        the whole window is fine; this isn't meant to scale to unbounded
        history the way Gmail's per-day streaming does.
        """
        # No "+ 'Z'" here - see _fetch_recent_events for why.
        time_min = window.start.isoformat()
        time_max = window.end.isoformat()

        events: List[Dict] = []
        page_token = window.page_token
        while True:
            events_result = await self._call(
                lambda: self._service.events().list(
                    calendarId=calendar_id,
                    timeMin=time_min,
                    timeMax=time_max,
                    maxResults=self.max_results_per_page,
                    pageToken=page_token,
                    singleEvents=True,
                    orderBy='startTime'
                ).execute(),
                f"calendar events.list ({calendar_id})",
            )

            events.extend(events_result.get('items', []))

            page_token = events_result.get('nextPageToken')
            if not page_token:
                break

        for event in reversed(events):
            if self.exclude_cancelled and event.get('status') == 'cancelled':
                continue
            yield self._parse_event(event, calendar_id)
    
    def _parse_event(self, event: Dict, calendar_id: str) -> Dict:
        """Parse Calendar event into structured format."""
        start = event.get('start', {})
        end = event.get('end', {})
        
        start_time = start.get('dateTime') or start.get('date')
        end_time = end.get('dateTime') or end.get('date')
        
        attendees = []
        for att in event.get('attendees', []):
            attendees.append({
                'email': att.get('email', ''),
                'name': att.get('displayName', ''),
                'status': att.get('responseStatus', ''),
                'optional': att.get('optional', False)
            })
        
        return {
            'id': event['id'],
            'calendar_id': calendar_id,
            'google_event_id': event.get('id', ''),
            'google_etag': event.get('etag', ''),
            'status': event.get('status', 'CONFIRMED'),
            'title': event.get('summary', ''),
            'description': event.get('description', ''),
            'location': event.get('location', ''),
            'start_time': start_time,
            'end_time': end_time,
            'timezone': event.get('timeZone', 'UTC'),
            'is_all_day': 'date' in start,
            'organizer_email': event.get('organizer', {}).get('email', ''),
            'html_link': event.get('htmlLink', ''),
            'recurrence': event.get('recurrence', []),
            'attendees': attendees,
            'raw_data': event,
            'google_updated_at': event.get('updated', '')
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
            calendar_list = self._service.calendarList().list().execute()
            return 'items' in calendar_list
        except:
            return False


# Register the connector, its processor, and its persist function together -
# see connectors/gmail.py for why this is the only place that needs to know.
ConnectorRegistry.register(
    "calendar",
    CalendarConnector,
    processor=CalendarProcessor(),
    persist_fn=persistence.persist_calendar_event,
)