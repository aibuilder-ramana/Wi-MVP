"""Base connector interface for all data sources."""
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, AsyncIterator, Type
from datetime import datetime
from dataclasses import dataclass, field
from enum import Enum
import uuid
from abc import abstractmethod

from ..config.connector_config import ConnectorType
from ..config import get_settings


class SyncStateTracker:
    """Tracks sync state for a connector including last fetch time and range."""
    
    def __init__(self):
        self.last_fetch_at: Optional[datetime] = None
        self.last_fetch_range_start: Optional[datetime] = None
        self.last_fetch_range_end: Optional[datetime] = None
        self.last_sync_token: Optional[str] = None
        self.last_sync_at: Optional[datetime] = None
        self.sync_status: str = "INITIAL_SYNC"
        self.last_error: Optional[str] = None
        self.last_error_at: Optional[datetime] = None
        self.total_records_fetched: int = 0
        self.total_records_processed: int = 0
    
    def update_fetch_range(self, start: datetime, end: datetime):
        """Update the fetch range tracking."""
        self.last_fetch_range_start = start
        self.last_fetch_range_end = end
        self.last_fetch_at = datetime.utcnow()
    
    def update_sync_token(self, token: str):
        """Update the sync token for incremental sync."""
        self.last_sync_token = token
        self.last_sync_at = datetime.utcnow()
    
    def record_fetch(self, count: int):
        """Record a successful fetch."""
        self.total_records_fetched += count
        self.total_records_processed += count
    
    def record_error(self, error: str):
        """Record an error."""
        self.last_error = str(error)
        self.last_error_at = datetime.utcnow()
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for persistence."""
        return {
            "last_fetch_at": self.last_fetch_at.isoformat() if self.last_fetch_at else None,
            "last_fetch_range_start": self.last_fetch_range_start.isoformat() if self.last_fetch_range_start else None,
            "last_fetch_range_end": self.last_fetch_range_end.isoformat() if self.last_fetch_range_end else None,
            "last_sync_token": self.last_sync_token,
            "last_sync_at": self.last_sync_at.isoformat() if self.last_sync_at else None,
            "sync_status": self.sync_status,
            "last_error": self.last_error,
            "last_error_at": self.last_error_at.isoformat() if self.last_error_at else None,
            "total_records_fetched": self.total_records_fetched,
            "total_records_processed": self.total_records_processed,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SyncStateTracker":
        tracker = cls()
        tracker.last_fetch_at = datetime.fromisoformat(data["last_fetch_at"]) if data.get("last_fetch_at") else None
        tracker.last_fetch_range_start = datetime.fromisoformat(data["last_fetch_range_start"]) if data.get("last_fetch_range_start") else None
        tracker.last_fetch_range_end = datetime.fromisoformat(data["last_fetch_range_end"]) if data.get("last_fetch_range_end") else None
        tracker.last_sync_token = data.get("last_sync_token")
        tracker.last_sync_at = datetime.fromisoformat(data["last_sync_at"]) if data.get("last_sync_at") else None
        tracker.sync_status = data.get("sync_status", "INITIAL_SYNC")
        tracker.last_error = data.get("last_error")
        tracker.last_error_at = datetime.fromisoformat(data["last_error_at"]) if data.get("last_error_at") else None
        tracker.total_records_fetched = data.get("total_records_fetched", 0)
        tracker.total_records_processed = data.get("total_records_processed", 0)
        return tracker


class ConnectorConfig:
    """Configuration for a connector loaded from config."""
    
    def __init__(
        self,
        connector_type: str,
        connection_id: uuid.UUID,
        user_id: uuid.UUID,
        access_token: str,
        refresh_token: str,
        scopes: List[str],
        config: Optional[Dict[str, Any]] = None
    ):
        self.connector_type = connector_type
        self.connection_id = connection_id
        self.user_id = user_id
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.scopes = scopes
        self.config = config or {}

        # Every fallback below only fires if the caller's config dict
        # omits the key - sync/connections.py (the real caller) always
        # supplies all of them, sourced from SyncTuningConfig (env-var
        # backed, see config/__init__.py) - these are just a safety net for
        # any other caller that constructs a ConnectorConfig directly.
        sync_settings = get_settings().sync
        self.max_results_per_page = self.config.get(
            "max_results_per_page", sync_settings.max_results_per_page
        )
        # max_fetch_days is set instead via 'max_fetch_days' in the config
        # dict, sourced from wi_data_access's IngestionConfig.default_full_sync_days
        # (env var INGESTION_DEFAULT_FULL_SYNC_DAYS) - see connections.py.
        # Not read from SyncTuningConfig since it's a cross-service value
        # (wi_web_service also reads it when triggering a sync).
        self.max_fetch_days = self.config.get("max_fetch_days", 30)
        self.batch_size = self.config.get("batch_size", sync_settings.batch_size)
        self.enable_push_notifications = self.config.get("enable_push_notifications", True)

        # Rate limiting - see connectors/retry.py for what actually reads
        # this. No max_concurrent_requests: fetching is fully sequential
        # per connector today (see sync/runner.py), so there is no
        # concurrent-request count to bound.
        self.rate_limit_per_minute = self.config.get(
            "rate_limit_per_minute", sync_settings.rate_limit_per_minute
        )

        # Retry config
        self.max_retries = self.config.get("max_retries", sync_settings.max_retries)
        self.retry_backoff_base = self.config.get(
            "retry_backoff_base", sync_settings.retry_backoff_base
        )
        self.retry_max_backoff = self.config.get(
            "retry_max_backoff", sync_settings.retry_max_backoff
        )


class SyncWindow:
    """Represents a time window for data fetching."""
    
    def __init__(
        self,
        start: datetime,
        end: datetime,
        sync_token: Optional[str] = None,
        page_token: Optional[str] = None
    ):
        self.start = start
        self.end = end
        self.sync_token = sync_token
        self.page_token = page_token
    
    @property
    def duration_days(self) -> int:
        return (self.end - self.start).days
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "sync_token": self.sync_token,
            "page_token": self.page_token,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SyncWindow":
        return cls(
            start=datetime.fromisoformat(data["start"]),
            end=datetime.fromisoformat(data["end"]),
            sync_token=data.get("sync_token"),
            page_token=data.get("page_token"),
        )


class RawData:
    """Raw data from a connector."""
    
    def __init__(
        self,
        source_id: str,
        connector_type: str,
        raw_data: Dict[str, Any],
        fetched_at: datetime,
        metadata: Optional[Dict[str, Any]] = None
    ):
        self.source_id = source_id
        self.connector_type = connector_type
        self.raw_data = raw_data
        self.fetched_at = fetched_at
        self.metadata = metadata or {}
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "connector_type": self.connector_type,
            "raw_data": self.raw_data,
            "fetched_at": self.fetched_at.isoformat(),
            "metadata": self.metadata,
        }


class BaseConnector(ABC):
    """Base interface for all connectors with generic sync state tracking."""
    
    # Connector type identifier (override in subclass)
    CONNECTOR_TYPE: str = ""
    
    # Required OAuth scopes for this connector
    REQUIRED_SCOPES: List[str] = []
    
    # Data model class to use for storage
    DATA_MODEL: Optional[Type] = None
    
    def __init__(
        self,
        config: ConnectorConfig,
        sync_state: Optional[Dict[str, Any]] = None
    ):
        self.config = config
        self.sync_state = SyncStateTracker.from_dict(sync_state) if sync_state else SyncStateTracker()
        self._service = None
        self._credentials = None
        
        # Load connector-specific config
        self._load_connector_config()
    
    def _load_connector_config(self):
        """Load connector-specific configuration from config."""
        # Override in subclass for connector-specific config
        pass
    
    @property
    def connector_type(self) -> str:
        return self.CONNECTOR_TYPE or self.__class__.__name__.replace("Connector", "").lower()
    
    @abstractmethod
    async def authenticate(self) -> bool:
        """Authenticate and refresh tokens if needed."""
        pass
    
    @abstractmethod
    async def fetch_incremental(
        self,
        window: Optional[SyncWindow] = None
    ) -> AsyncIterator[Any]:
        """Fetch incremental data using sync tokens."""
        pass
    
    @abstractmethod
    async def fetch_full(
        self,
        window: Optional[SyncWindow] = None
    ) -> AsyncIterator[Any]:
        """Fetch all data within a time window (for initial sync)."""
        pass
    
    @abstractmethod
    async def fetch_range(
        self,
        start: datetime,
        end: datetime,
        page_token: Optional[str] = None
    ) -> AsyncIterator[Any]:
        """Fetch data for a specific time range."""
        pass
    
    @abstractmethod
    async def get_sync_state(self) -> Dict[str, Any]:
        """Get current sync state for persistence."""
        pass
    
    @abstractmethod
    async def set_sync_state(self, state: Dict[str, Any]) -> None:
        """Set sync state from persisted data."""
        pass
    
    @abstractmethod
    async def test_connection(self) -> bool:
        """Test if the connector is working."""
        pass
    
    async def get_sync_window(
        self,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        max_days: Optional[int] = None
    ) -> SyncWindow:
        """Calculate the sync window based on last fetch and config.

        Resumes from last_sync_at (the real, persisted "when did this
        connection last finish successfully" - see sync/state.py's
        save_sync_state, which sets last_successful_sync_at on every
        successful pass and IS correctly loaded back onto a fresh
        connector instance) rather than last_fetch_range_end, which
        nothing in this codebase ever actually sets (update_fetch_tracking,
        the only method that would set it, is never called) - relying on
        it meant this always fell through to the max_fetch_days default,
        re-scanning the same window on every single incremental run
        forever instead of narrowing to what's new since last time.
        """
        now = datetime.utcnow()

        # Default end time is now
        end = until or now

        # Calculate start time
        if since:
            start = since
        elif self.sync_state.last_sync_at:
            start = self.sync_state.last_sync_at
        else:
            # Default to config max_fetch_days or 30 days
            max_days = max_days or self.config.config.get("max_fetch_days", 30)
            start = end - timedelta(days=max_days)
        
        # Get sync token if available
        sync_token = getattr(self, 'sync_state', None)
        sync_token_value = self.sync_state.last_sync_token if self.sync_state else None
        
        return SyncWindow(
            start=start,
            end=end,
            sync_token=sync_token_value
        )
    
    def update_fetch_tracking(self, window: SyncWindow, count: int):
        """Update internal fetch tracking."""
        self.sync_state.update_fetch_range(window.start, window.end)
        self.sync_state.record_fetch(count)
    
    def get_sync_state_for_persistence(self) -> Dict[str, Any]:
        """Get sync state for persistence to database."""
        return {
            **self.sync_state.to_dict(),
            "connector_type": self.connector_type,
            "updated_at": datetime.utcnow().isoformat(),
        }
    
    async def __aenter__(self):
        await self.authenticate()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        pass


class ConnectorRegistry:
    """The single source of truth for what connector types exist.

    Each connector module (gmail.py, calendar.py, drive.py) registers itself
    exactly once, at import time, with everything needed to use it: the
    connector class itself (which already carries REQUIRED_SCOPES), its
    processor, and its persist function. Every other component -
    sync/connections.py's scope matching, SyncRunner's processor/persist
    dispatch, pipeline.py's default connector-type lists - reads this
    registry instead of hardcoding its own copy of "gmail, calendar, drive".
    Adding a new connector means adding one registration call here and
    nowhere else in that call chain.
    """

    _connectors: Dict[str, Type] = {}
    _processors: Dict[str, Any] = {}
    _persist_fns: Dict[str, Any] = {}

    @classmethod
    def register(
        cls,
        connector_type: str,
        connector_class: Type,
        processor: Optional[Any] = None,
        persist_fn: Optional[Any] = None,
    ):
        key = connector_type.lower()
        cls._connectors[key] = connector_class
        if processor is not None:
            cls._processors[key] = processor
        if persist_fn is not None:
            cls._persist_fns[key] = persist_fn

    @classmethod
    def get(cls, connector_type: str) -> Type:
        key = connector_type.lower()
        if key not in cls._connectors:
            raise ValueError(f"No connector registered for {connector_type}")
        return cls._connectors[key]

    @classmethod
    def get_required_scopes(cls, connector_type: str) -> List[str]:
        return cls.get(connector_type).REQUIRED_SCOPES

    @classmethod
    def get_processor(cls, connector_type: str) -> Optional[Any]:
        return cls._processors.get(connector_type.lower())

    @classmethod
    def get_persist_fn(cls, connector_type: str) -> Optional[Any]:
        return cls._persist_fns.get(connector_type.lower())

    @classmethod
    def create(
        cls,
        connector_type: str,
        config: ConnectorConfig,
        sync_state: Optional[Dict[str, Any]] = None
    ):
        connector_class = cls.get(connector_type)
        return connector_class(config, sync_state)

    @classmethod
    def list_registered(cls) -> List[str]:
        return list(cls._connectors.keys())


# Import at the end to avoid circular imports
from typing import AsyncIterator, Callable
from datetime import timedelta